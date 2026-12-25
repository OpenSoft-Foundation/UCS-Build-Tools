#!/usr/bin/env python3
"""Run a built UCS disk image in QEMU.

Examples:
    ./run_qemu.py path/to/ucs.img
    ./run_qemu.py path/to/ucs.img --terminal
"""

import argparse
import os
import sys
from pathlib import Path

DEFAULT_QEMU = "qemu-system-x86_64"
DEBUG_EXIT = "isa-debug-exit,iobase=0xf4,iosize=0x04"


def build_qemu_command(image: Path, terminal: bool, qemu: str) -> list[str]:
    command = [
        qemu,
        "-drive", f"format=raw,file={image}",
        "-m", "128M",
        "-no-reboot",
        "-device", DEBUG_EXIT,
        "-serial", "stdio",
        "-monitor", "none",
    ]
    if terminal:
        command.extend(["-display", "none"])
    return command


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("image", help="path to the built UCS disk image")
    parser.add_argument(
        "-t", "--terminal",
        action="store_true",
        help="run without a graphical display, using serial on this terminal",
    )
    parser.add_argument(
        "--qemu",
        default=os.environ.get("QEMU", DEFAULT_QEMU),
        help="QEMU executable to run (default: %(default)s)",
    )
    args = parser.parse_args()

    image = Path(args.image)
    if not image.is_file():
        print(f"run_qemu: image not found: {image}", file=sys.stderr)
        return 1

    command = build_qemu_command(image, args.terminal, args.qemu)
    try:
        os.execvp(command[0], command)
    except FileNotFoundError:
        print(f"run_qemu: QEMU executable not found: {args.qemu}", file=sys.stderr)
        return 127
    except OSError as exc:
        print(f"run_qemu: failed to start QEMU: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
