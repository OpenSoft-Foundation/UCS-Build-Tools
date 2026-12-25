#!/usr/bin/env python3
"""UCS disk image builder TUI with an extensible module system.

Modules are JSON manifests discovered from the bundled ``modules/`` directory
and any extra directories supplied with ``--modules-dir`` or the
``UCS_BUILD_MODULES`` environment variable. Every configured module appears
automatically in the TUI with an editable repository path and its make
variable is passed to the UCS-kernel image build.

Bundled modules: UCS-kernel (primary build target), moonshine, UCShell,
Kadaver, and pkgman. Arrow keys move, Enter selects/edits, 'e' edits a path,
and 'q' quits.

Default paths are discovered relative to this tools repository (sibling
checkouts), and can be overridden with command-line options or environment
variables such as UCS_DIR, MOONSHINE_DIR, UCSHELL_DIR, KADAVAR_DIR,
PKGMAN_DIR, and BUILDS_DIR. Use ``--list-modules`` to inspect the loaded
module registry without starting the TUI.
"""

from __future__ import annotations

import argparse
import curses
from dataclasses import dataclass
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path

try:
    from .ucs_modules import (
        ModuleError,
        WORKSPACE_ROOT,
        active_module_paths,
        build_command,
        load_modules,
        missing_required_modules,
        primary_module,
        resolve_module_paths,
    )
except ImportError:
    from ucs_modules import (
        ModuleError,
        WORKSPACE_ROOT,
        active_module_paths,
        build_command,
        load_modules,
        missing_required_modules,
        primary_module,
        resolve_module_paths,
    )


def _discover(env_name: str, *candidates: Path) -> str:
    """Use an environment override, else the first existing sibling path."""
    override = os.environ.get(env_name)
    if override:
        return os.path.abspath(os.path.expanduser(override))
    cwd = Path.cwd()
    for candidate in candidates:
        if candidate.is_dir():
            return str(candidate)
        cwd_candidate = cwd / candidate.name
        if cwd_candidate.is_dir():
            return str(cwd_candidate)
    return str(candidates[0])


DEFAULT_BUILDS_DIR = _discover(
    "BUILDS_DIR",
    WORKSPACE_ROOT / "Builds",
)


@dataclass(frozen=True)
class MenuEntry:
    kind: str
    key: str
    label: str


def safe_curs_set(visibility):
    """Some terminals don't support cursor visibility; ignore that."""
    try:
        curses.curs_set(visibility)
    except curses.error:
        pass


def get_term_size():
    """Get current terminal size."""
    try:
        return curses.LINES, curses.COLS
    except curses.error:
        return 24, 80  # fallback size


def menu_entries(modules, paths, builds_dir):
    entries = [MenuEntry("build", "build", "Build UCS disk image")]
    for module in modules:
        role = "primary" if module.primary else (
            "required" if module.required else "optional"
        )
        path = paths.get(module.id, "")
        missing = "" if os.path.isdir(path) else " [missing]"
        label = f"{module.name} [{role}] folder: {path}{missing}"
        entries.append(MenuEntry("module", module.id, label))
    entries.append(MenuEntry("builds", "builds",
                             f"Builds folder: {builds_dir}"))
    entries.append(MenuEntry("quit", "quit", "Quit"))
    return entries


def draw_menu(stdscr, entries, sel, status):
    stdscr.erase()
    h, w = get_term_size()
    width = max(1, w - 1)
    stdscr.addnstr(0, 0, "UCS Disk Image Builder", width, curses.A_BOLD)
    stdscr.addnstr(
        1, 0,
        "up/down: move   enter: select/edit   e: edit   q: quit",
        width, curses.A_DIM,
    )

    start = 3
    visible_rows = max(1, h - start - 2)
    offset = 0
    if sel >= visible_rows:
        offset = sel - visible_rows + 1
    if offset > max(0, len(entries) - visible_rows):
        offset = max(0, len(entries) - visible_rows)
    for row, index in enumerate(range(offset,
                                     min(len(entries),
                                         offset + visible_rows))):
        entry = entries[index]
        marker = "> " if index == sel else "  "
        attr = curses.A_REVERSE if index == sel else curses.A_NORMAL
        stdscr.addnstr(start + row, 0, marker + entry.label, width, attr)

    status_row = min(h - 1, start + min(len(entries), visible_rows) + 1)
    stdscr.addnstr(status_row, 0, status, width, curses.A_DIM)


def edit_path(stdscr, title, current):
    """Simple one-line path editor. Returns the new string or None on Esc."""
    curses.echo()
    safe_curs_set(1)
    stdscr.erase()
    h, w = get_term_size()
    width = max(1, w - 1)
    stdscr.addnstr(0, 0, title, width, curses.A_BOLD)
    stdscr.addnstr(1, 0, "(enter to accept, esc to cancel)", width, curses.A_DIM)
    stdscr.addnstr(3, 0, "path: ", width, curses.A_BOLD)
    stdscr.clrtoeol()

    buf = current
    stdscr.addnstr(3, 6, buf, max(1, w - 8))
    stdscr.refresh()

    while True:
        key = stdscr.getch()
        if key in (curses.KEY_ENTER, 10, 13):
            result = buf
            break
        if key == 27:  # ESC
            result = None
            break
        if key in (curses.KEY_BACKSPACE, 127, 8):
            buf = buf[:-1]
        elif 32 <= key < 127:
            if len(buf) < max(0, w - 10):
                buf += chr(key)
        stdscr.move(3, 6)
        stdscr.clrtoeol()
        stdscr.addnstr(3, 6, buf, max(1, w - 8))
        stdscr.refresh()

    curses.noecho()
    safe_curs_set(0)
    return result


def build_image(stdscr, modules, paths, builds_dir):
    """Run the UCS image build; show its output. Returns a status string."""
    missing = missing_required_modules(modules, paths)
    if missing:
        names = ", ".join(module.name for module in missing)
        return f"error: missing required module folder(s): {names}"

    active = active_module_paths(modules, paths)
    try:
        cmd = build_command(modules, active, builds_dir)
    except ModuleError as exc:
        return f"error: {exc}"

    primary = primary_module(modules)
    builds_abs = os.path.abspath(os.path.expanduser(builds_dir))
    image_path = os.path.join(builds_abs, primary.image_name or "ucs.img")
    if os.path.exists(image_path):
        try:
            os.remove(image_path)
        except OSError as exc:
            return f"error: cannot remove stale image: {exc}"

    stdscr.erase()
    h, w = get_term_size()
    width = max(1, w - 1)
    stdscr.addnstr(0, 0, "Building UCS disk image...", width, curses.A_BOLD)
    stdscr.addnstr(1, 0, shlex.join(cmd), width, curses.A_DIM)
    stdscr.refresh()

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=600)
    except FileNotFoundError:
        return "error: 'make' not found"
    except subprocess.TimeoutExpired:
        return "error: build timed out"
    except OSError as exc:
        return f"error: subprocess failed: {exc}"

    out = (proc.stdout or "") + (proc.stderr or "")
    stdscr.erase()
    stdscr.addnstr(0, 0, "Build output (q to return):", width, curses.A_BOLD)
    lines = out.splitlines() or ["(no output)"]
    visible = lines[-(max(1, h - 3)):]
    for i, line in enumerate(visible):
        if i + 2 < h:
            stdscr.addnstr(2 + i, 0, line, width)

    stdscr.refresh()
    while True:
        key = stdscr.getch()
        if key in (ord('q'), ord('Q'), 27):
            break

    if proc.returncode == 0:
        return f"build: OK ({os.path.join(builds_abs, primary.image_name or 'ucs.img')})"
    return f"build: FAILED (exit {proc.returncode})"


def handle_resize(sig, frame):
    """Handle terminal resize signal."""
    # Just redraw the menu - curses will automatically update the size.
    pass


def _pre_parse_module_dirs(argv):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--modules-dir", action="append", default=[])
    pre_args, _ = parser.parse_known_args(argv)
    return [Path(path) for path in pre_args.modules_dir]


def build_parser(modules):
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("ucs_dir_pos", nargs="?",
                        help="primary UCS-kernel repository folder")
    parser.add_argument("ucshell_dir_pos", nargs="?",
                        help="UCShell repository folder")
    parser.add_argument("moonshine_dir_pos", nargs="?",
                        help="moonshine repository folder")
    parser.add_argument("--modules-dir", action="append", default=[],
                        metavar="DIR",
                        help="load extra module manifests from DIR (repeatable)")
    parser.add_argument("--module", action="append", default=[],
                        metavar="ID=PATH",
                        help="set a module repository path (repeatable)")
    parser.add_argument("--builds-dir",
                        help="folder for output disk images "
                             "(default: sibling Builds/)")
    parser.add_argument("--list-modules", action="store_true",
                        help="print loaded modules and resolved paths, then exit")
    parser.add_argument("--print-command", action="store_true",
                        help="print the make build command, then exit")

    for module in modules:
        flags = [f"--{module.id}-dir"]
        flags.extend(f"--{alias}-dir" for alias in module.aliases)
        parser.add_argument(
            *flags,
            dest=module.cli_dest,
            metavar="DIR",
            help=f"{module.name} repository folder",
        )
    return parser


def parse_args(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    extra_dirs = _pre_parse_module_dirs(raw_argv)
    try:
        modules = load_modules(extra_dirs)
    except ModuleError as exc:
        raise SystemExit(f"mkimage_tui: {exc}")

    parser = build_parser(modules)
    args = parser.parse_args(raw_argv)

    known_ids = {module.id for module in modules}
    overrides = {}
    for spec in args.module:
        if "=" not in spec:
            parser.error("--module expects ID=PATH")
        module_id, module_path = spec.split("=", 1)
        module_id = module_id.strip()
        if module_id not in known_ids:
            parser.error(f"unknown module id: {module_id!r}")
        if not module_path.strip():
            parser.error("--module path must not be empty")
        overrides[module_id] = module_path.strip()

    for module in modules:
        value = getattr(args, module.cli_dest, None)
        if value is not None:
            overrides[module.id] = value

    primary = primary_module(modules)
    if args.ucs_dir_pos:
        overrides[primary.id] = args.ucs_dir_pos
    if args.ucshell_dir_pos and "ucshell" in known_ids:
        overrides["ucshell"] = args.ucshell_dir_pos
    if args.moonshine_dir_pos and "moonshine" in known_ids:
        overrides["moonshine"] = args.moonshine_dir_pos

    paths = resolve_module_paths(modules, overrides)
    builds_dir = args.builds_dir or DEFAULT_BUILDS_DIR
    return args, modules, paths, os.path.abspath(
        os.path.expanduser(builds_dir)
    )


def print_modules(modules, paths):
    for module in modules:
        role = "primary" if module.primary else (
            "required" if module.required else "optional"
        )
        details = f" env={module.env}"
        if module.make_var:
            details += f" make={module.make_var}"
        module_path = paths.get(module.id, "")
        state = "" if os.path.isdir(module_path) else " (missing)"
        print(f"{module.name} [{role}]{details}: {module_path}{state}")
        if module.description:
            print(f"  {module.description}")


def tui_main(stdscr, modules, paths, builds_dir):
    safe_curs_set(0)
    stdscr.keypad(True)
    signal.signal(signal.SIGWINCH, handle_resize)

    modules_by_id = {module.id: module for module in modules}
    status = f"{len(modules)} module(s) loaded"
    sel = 0

    while True:
        entries = menu_entries(modules, paths, builds_dir)
        sel %= len(entries)
        draw_menu(stdscr, entries, sel, status)
        key = stdscr.getch()

        if key in (ord('q'), ord('Q')):
            break

        if key == curses.KEY_UP or key == ord('k'):
            sel = (sel - 1) % len(entries)
            continue
        if key == curses.KEY_DOWN or key == ord('j'):
            sel = (sel + 1) % len(entries)
            continue

        if key in (curses.KEY_ENTER, 10, 13) or key in (ord('e'), ord('E')):
            entry = entries[sel]
            if entry.kind == "build":
                if key in (curses.KEY_ENTER, 10, 13):
                    status = build_image(stdscr, modules, paths, builds_dir)
            elif entry.kind == "module":
                module = modules_by_id[entry.key]
                new = edit_path(stdscr,
                                f"{module.name} repository folder",
                                paths.get(module.id, ""))
                if new is not None:
                    paths[module.id] = new
                    status = f"updated {module.name} folder"
                else:
                    status = ""
            elif entry.kind == "builds":
                new = edit_path(stdscr, "Builds output folder", builds_dir)
                if new is not None:
                    builds_dir = new
                    status = "updated Builds folder"
                else:
                    status = ""
            elif entry.kind == "quit":
                break


def cli(argv=None):
    args, modules, paths, builds_dir = parse_args(argv)

    if args.list_modules:
        print_modules(modules, paths)
    if args.print_command:
        missing = missing_required_modules(modules, paths)
        if missing:
            names = ", ".join(module.name for module in missing)
            print(f"mkimage_tui: missing required module(s): {names}",
                  file=sys.stderr)
            return 1
        active = active_module_paths(modules, paths)
        try:
            command = build_command(modules, active, builds_dir)
        except ModuleError as exc:
            print(f"mkimage_tui: {exc}", file=sys.stderr)
            return 1
        print(shlex.join(command))
    if args.list_modules or args.print_command:
        return 0

    curses.wrapper(tui_main, modules, paths, builds_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
