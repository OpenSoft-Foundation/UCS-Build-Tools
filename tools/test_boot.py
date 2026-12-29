#!/usr/bin/env python3
"""Automated QEMU smoke tests for UCS + Moonshine.

Phase 1: boot headless over serial, run shell commands, exercise the PMM,
         kernel heap, timer, and the ring-3/syscall demo, then exit QEMU via
         the isa-debug-exit device.
Phase 2: boot headless with an HMP monitor socket and a serial log file,
         inject "help<enter>" through the emulated PS/2 keyboard with
         sendkey, and verify the keyboard IRQ path works.
"""

import argparse
import os
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

QEMU = "qemu-system-x86_64"
DEBUG_EXIT = "isa-debug-exit,iobase=0xf4,iosize=0x04"

SERIAL_TIMEOUT = 30.0
KEYBOARD_TIMEOUT = 15.0
BOOT_WAIT = 1.5  # time to wait for QEMU/Moonshine/UCS to reach the shell


def normalize(data: bytes) -> str:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").decode("utf-8", "replace")


def qemu_base(image: str, qemu: str = QEMU) -> list[str]:
    return [
        qemu,
        "-drive", f"format=raw,file={image}",
        "-m", "128M",
        "-no-reboot",
        "-display", "none",
        # virtio-net NIC so the ifconfig/ping network commands can be exercised.
        "-device", "virtio-net-pci,netdev=n0",
        "-netdev", "user,id=n0",
    ]


def run_serial_phase(image: str, timeout: float = SERIAL_TIMEOUT,
                     qemu: str = QEMU,
                     expected_version: str | None = None) -> tuple[bool, str]:
    # Terminal line-editing checks are interleaved with normal commands:
    #   - recall the previous command with the Up-arrow escape sequence
    #   - backspace an edited character
    #   - Ctrl+U kills the line, followed by a replacement command
    #   - history lists commands, clear emits ANSI erase + home
    #
    # Send one step at a time and wait for the shell to finish it before sending
    # the next. Blasting the whole batch into QEMU's 16550 UART FIFO drops
    # input while the guest is busy printing a long command (such as pkgman
    # help), which used to make this test flaky and could eat the "y" prompt
    # response. Each step is (bytes to send, marker to wait for afterwards).
    prompt = b"\r\nucs> "
    steps = [
        (b"help\n", prompt),
        (b"info\n", prompt),
        (b"mem\n", prompt),
        (b"cpu\n", prompt),
        (b"map\n", prompt),
        (b"heaptest\n", prompt),
        (b"runuser\n", prompt),
        (b"sleep 30\n", prompt),
        (b"echo hello from UCS\n", prompt),
        (b"echo terminal-ok\n", prompt),
        (b"\x1b[A\n", prompt),            # history up + enter -> terminal-ok
        (b"echo abX\x7fc\n", prompt),     # backspace removes X -> "abc"
        (b"echo killme\x15echo survived\n", prompt),  # Ctrl+U + new command
        (b"history\n", prompt),
        (b"clear\n", b"\x1b[2J\x1b[Hucs> "),  # ANSI erase + home
        (b"echo after-clear\n", prompt),
        (b"stty size\n", prompt),             # terminal size: rows columns
        (b"echo $COLUMNS\n", prompt),         # $COLUMNS from active screen width
        (b"echo $LINES\n", prompt),           # $LINES from active screen height
        (b"dev\n", prompt),                   # list registered device drivers
        (b"dev write com1 hello-dev\n", prompt),  # write to serial driver
        (b"ls /dev\n", prompt),               # list /dev device nodes
        (b"ifconfig\n", prompt),              # show network interface config
        (b"ls /\n", prompt),
        (b"ls /bin\n", prompt),
        (b"hello\n", prompt),
        (b"hello alpha beta\n", prompt),
        (b"/bin/hello direct\n", prompt),
        (b"bash\n", prompt),
        (b"cat /motd\n", prompt),
        (b"cd /bin\n", prompt),
        (b"pwd\n", prompt),
        (b"ls\n", prompt),
        (b"cd ..\n", prompt),
        (b"pwd\n", prompt),
        (b"pkgman --version\n", prompt),
        (b"pkgman help\n", prompt),
        (b"pkgman list\n", prompt),
        (b"pkgman install /libdemo.keg\n", prompt),
        (b"pkgman install /demo.keg\n", prompt),
        (b"pkgman list\n", prompt),
        (b"pkgman remove demo\n", prompt),
        (b"pkgman load /demo.ikeg\n", b"[y/N]: "),
        (b"y\n", prompt),
        (b"pkgman list\n", prompt),
        (b"pkgman remove demo libdemo\n", prompt),
        (b"pkgman list\n", prompt),
        # With libdemo removed, loading demo.ikeg reports the missing dependency
        # and returns to the shell without hanging on the confirmation prompt.
        (b"pkgman load /demo.ikeg\n", prompt),
        (b"pkgman list\n", prompt),
        (b"pkgman add-repo testrepo https://example.invalid/pkgs\n", prompt),
        (b"pkgman remove-repo testrepo\n", prompt),
        (b"quit\n", None),
    ]

    proc = subprocess.Popen(
        qemu_base(image, qemu) + [
            "-device", DEBUG_EXIT,
            "-serial", "stdio",
            "-monitor", "none",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    assert proc.stdin is not None and proc.stdout is not None
    stdout_fd = proc.stdout.fileno()
    out = bytearray()
    scan_pos = 0
    deadline = time.monotonic() + timeout

    def wait_for(marker: bytes) -> bool:
        nonlocal scan_pos
        while True:
            idx = out.find(marker, scan_pos)
            if idx >= 0:
                scan_pos = idx + len(marker)
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            ready, _, _ = select.select([stdout_fd], [], [],
                                        min(0.2, remaining))
            if not ready:
                continue
            chunk = os.read(stdout_fd, 4096)
            if not chunk:
                return False
            out.extend(chunk)

    timed_out = False
    try:
        if not wait_for(b"ucs> "):
            timed_out = True
        else:
            for send_data, marker in steps:
                proc.stdin.write(send_data)
                proc.stdin.flush()
                if marker is not None and not wait_for(marker):
                    timed_out = True
                    break
    except (BrokenPipeError, AssertionError):
        pass

    # Keep stdin open until QEMU exits: closing the stdio chardev early can make
    # QEMU tear down before all buffered serial input has been consumed.
    if not timed_out:
        try:
            proc.wait(timeout=max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
    if timed_out:
        proc.kill()
        proc.wait()
    # Drain any remaining serial output after the guest exits.
    while True:
        ready, _, _ = select.select([stdout_fd], [], [], 0)
        if not ready:
            break
        chunk = os.read(stdout_fd, 4096)
        if not chunk:
            break
        out.extend(chunk)

    if timed_out:
        return False, "serial phase timed out\n" + normalize(bytes(out))

    log = normalize(bytes(out))
    failures = []
    required = [
        "Moonshine stage 2",
        "Kernel loaded, entering long mode",
        "Bootloader: Moonshine",
        "OpenSoft Foundation",
        "UCS shell ready.",
        "Physical memory manager:",
        "E820 memory map",
        "heaptest: after free used=0 bytes",
        "Hello from ring 3 (UCS user mode)!",
        "user: exit(42)",
        "runuser: returned 42",
        "sleeping 30 ms...",
        "awake",
        "hello from UCS",
        "terminal-ok",
        "\nabc\n",
        "\nsurvived\n",
        "echo terminal-ok",
        "\x1b[2J\x1b[H",
        "after-clear",
        "48 128",
        "\n128\n",
        "\n48\n",
        "Registered drivers",
        "com1",
        "hello-dev",
        "/dev:",
        "  com1",
        "dev: wrote",
        "eth0:",
        "HWaddr",
        "inet addr:",
        "gateway:",
        "d bin\n",
        "f bash\n",
        "f hello\n",
        "Hello from /bin/hello!",
        "argc=1\n",
        "argc=3\n",
        "argv[1]=alpha\n",
        "argv[2]=beta\n",
        "argv[0]=/bin/hello\n",
        "argv[1]=direct\n",
        "Welcome to UCS!",
        "This message is read from the system partition",
        "current directory: /bin\n",
        "current directory: /\n",
        "pkgman version 1.6.1",
        "Auro-compatible package manager for UCS",
        "Installing /libdemo.keg...",
        "Successfully installed /libdemo.keg",
        "Installing /demo.keg...",
        "Successfully installed /demo.keg",
        "Package:        demo",
        "Checksum verified:",
        "Successfully downloaded demo.keg",
        "Failed to install dependency 'libdemo'",
        "Added repository 'testrepo'",
        "Removed repository 'testrepo'",
        "quit: requesting debug exit",
    ]
    for marker in required:
        if marker not in log:
            failures.append(f"missing output: {marker!r}")
    for bad in ("PANIC", "EXCEPTION", "unknown command", "invalid opcode"):
        if bad in log:
            failures.append(f"unexpected error output: {bad!r}")
    if "[A" in log:
        failures.append("escape sequence leaked as literal text: '[A'")
    if log.count("\nterminal-ok\n") < 2:
        failures.append("history recall did not re-run 'echo terminal-ok'")
    if log.count("No packages installed") < 3:
        failures.append("pkgman list did not show empty state before/after removals")
    if log.count("\n  demo\n") < 2 or log.count("\n  libdemo\n") < 2:
        failures.append("pkgman list did not show installed demo/libdemo packages")
    if log.count("Successfully removed demo") < 2:
        failures.append("pkgman did not remove demo after direct install and load")
    if "Successfully removed libdemo" not in log:
        failures.append("pkgman did not remove libdemo")
    if expected_version:
        banner = f"UCS {expected_version} (x86_64)"
        if banner not in log:
            failures.append(f"missing expected version banner: {banner!r}")
    boot_idx = log.find("Boot: [ OK ] kernel ready")
    about_idx = log.find("A small portable-base x86_64 kernel")
    if boot_idx < 0 or about_idx < 0 or boot_idx > about_idx:
        failures.append("boot diagnostics did not appear before the UCS about banner")
    if proc.returncode != 1:
        failures.append(f"QEMU exit status {proc.returncode}, expected 1 (isa-debug-exit)")

    if failures:
        return False, "\n".join(failures) + "\n--- serial log ---\n" + log
    return True, log


def run_interrupt_phase(image: str, timeout: float = SERIAL_TIMEOUT,
                        qemu: str = QEMU) -> tuple[bool, str]:
    """Boot headless and verify Ctrl+C kills a foreground command over serial."""
    proc = subprocess.Popen(
        qemu_base(image, qemu) + [
            "-device", DEBUG_EXIT,
            "-serial", "stdio",
            "-monitor", "none",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    time.sleep(1.2)  # let SeaBIOS + Moonshine + UCS reach the shell
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"sleep 60000\n")
        proc.stdin.flush()
        time.sleep(0.3)
        proc.stdin.write(b"\x03")  # Ctrl+C interrupts the foreground sleep
        proc.stdin.flush()
        time.sleep(0.3)
        proc.stdin.write(b"echo interrupt-ok\nquit\n")
        proc.stdin.flush()
    except (BrokenPipeError, AssertionError):
        pass

    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        proc.wait()
    out = proc.stdout.read() if proc.stdout is not None else b""

    if timed_out:
        return False, "interrupt phase timed out\n" + normalize(out)

    log = normalize(out)
    failures = []
    required = [
        "sleeping 60000 ms...",
        "^C",
        "interrupt-ok",
        "quit: requesting debug exit",
    ]
    for marker in required:
        if marker not in log:
            failures.append(f"missing output: {marker!r}")
    if "\nawake\n" in log:
        failures.append("Ctrl+C did not stop the foreground sleep")
    if proc.returncode != 1:
        failures.append(f"QEMU exit status {proc.returncode}, expected 1 (isa-debug-exit)")

    if failures:
        return False, "\n".join(failures) + "\n--- serial log ---\n" + log
    return True, log


def run_keyboard_phase(image: str,
                       qemu: str = QEMU) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="ucs-kbd-") as tmp:
        sock_path = os.path.join(tmp, "monitor.sock")
        serial_path = os.path.join(tmp, "serial.log")
        proc = subprocess.Popen(
            qemu_base(image, qemu) + [
                "-monitor", f"unix:{sock_path},server,nowait",
                "-serial", f"file:{serial_path}",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Wait for the monitor socket to appear (QEMU is ready for HMP commands).
        mon = None
        try:
            sock_ready = False
            for _ in range(200):
                if os.path.exists(sock_path):
                    sock_ready = True
                    break
                time.sleep(0.05)
            if not sock_ready:
                return False, "monitor socket did not appear"

            mon = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            mon.settimeout(5.0)
            mon.connect(sock_path)
            time.sleep(BOOT_WAIT)  # boot to the shell

            def send(command: str) -> None:
                mon.sendall((command + "\n").encode())
                time.sleep(0.18)

            # Type "help" via the emulated PS/2 keyboard, press Enter.
            for key in "help":
                send(f"sendkey {key}")
            send("sendkey ret")
            time.sleep(0.4)

            # Type "echo kbdtst" via the emulated PS/2 keyboard, press Enter.
            for key in "echo kbdtst":
                send(f"sendkey {'spc' if key == ' ' else key}")
            send("sendkey ret")
            time.sleep(0.3)
            # Up arrow (extended scancode E0 48) recalls the last command.
            send("sendkey up")
            send("sendkey ret")
            time.sleep(0.4)

            # Backspace editing: type "echo abx", backspace, "c" -> "abc".
            for key in "echo abx":
                send(f"sendkey {'spc' if key == ' ' else key}")
            send("sendkey backspace")
            send("sendkey c")
            send("sendkey ret")
            time.sleep(0.5)

            # Foreground Ctrl+C from the PS/2 keyboard interrupts sleep.
            for key in "sleep 60000":
                send(f"sendkey {'spc' if key == ' ' else key}")
            send("sendkey ret")
            time.sleep(0.3)
            send("sendkey ctrl-c")
            time.sleep(0.3)
            for key in "echo kbdcancel":
                send(f"sendkey {'spc' if key == ' ' else key}")
            send("sendkey ret")
            time.sleep(0.4)

            send("quit")
            mon.close()
            mon = None
        except socket.timeout:
            return False, "keyboard test: monitor socket timed out"
        except socket.error as e:
            return False, f"keyboard test: socket error: {e}"
        finally:
            if mon is not None:
                try:
                    mon.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=KEYBOARD_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

        log = normalize(Path(serial_path).read_bytes()) if os.path.exists(serial_path) else ""
        failures = []
        if "UCS shell commands:" not in log:
            failures.append("keyboard-injected 'help' did not reach the shell")
        if log.count("\nkbdtst\n") < 2:
            failures.append("PS/2 Up-arrow history recall did not re-run 'echo kbdtst'")
        if "\nabc\n" not in log:
            failures.append("PS/2 Backspace editing did not produce 'abc'")
        if "^C" not in log or "kbdcancel" not in log:
            failures.append("PS/2 Ctrl+C did not interrupt the foreground sleep")
        if "\nawake\n" in log:
            failures.append("PS/2 Ctrl+C did not stop the foreground sleep")
        if "PANIC" in log or "EXCEPTION" in log:
            failures.append("exception/panic during keyboard test")
        if "[A" in log:
            failures.append("PS/2 Up-arrow escape sequence leaked as literal text")
        if failures:
            return False, "\n".join(failures) + "\n--- serial log ---\n" + log
        return True, log


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="path to bootable disk image")
    parser.add_argument("--qemu",
                        default=os.environ.get("QEMU", QEMU),
                        help="QEMU executable to run (default: %(default)s)")
    parser.add_argument("--expected-version",
                        help="require this UCS version in the boot banner")
    parser.add_argument("--show-log", action="store_true", help="print serial logs even on success")
    args = parser.parse_args()

    ok_serial, serial_log = run_serial_phase(
        args.image, qemu=args.qemu,
        expected_version=args.expected_version)
    print(f"[{'PASS' if ok_serial else 'FAIL'}] serial shell / memory / ring-3 test")
    if args.show_log or not ok_serial:
        print(serial_log)

    ok_interrupt, interrupt_log = run_interrupt_phase(args.image, qemu=args.qemu)
    print(f"[{'PASS' if ok_interrupt else 'FAIL'}] serial Ctrl+C foreground interrupt test")
    if args.show_log or not ok_interrupt:
        print(interrupt_log)

    ok_keyboard, keyboard_log = run_keyboard_phase(args.image, qemu=args.qemu)
    print(f"[{'PASS' if ok_keyboard else 'FAIL'}] PS/2 keyboard IRQ test")
    if args.show_log or not ok_keyboard:
        print(keyboard_log)

    if ok_serial and ok_interrupt and ok_keyboard:
        print("All tests passed.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())