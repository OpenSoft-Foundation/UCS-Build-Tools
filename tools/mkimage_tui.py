#!/usr/bin/env python3
"""UCS disk image builder TUI.

A small curses front-end that lets you pick the UCS project folder, the
UCShell repo folder, and the Moonshine checkout folder, then runs the
image build there and shows the result inline.  Arrow keys move, Enter
selects, 'e' edits a path, 'q' quits.
"""

import curses
import os
import subprocess
import sys
import signal

DEFAULT_UCS_DIR = "/home/ecjonas/Projects/UCS/UCS"
DEFAULT_UCSHELL_DIR = "/home/ecjonas/Projects/UCS/UCShell"
DEFAULT_MOONSHINE_DIR = "/home/ecjonas/Projects/UCS/moonshine"

MENU_BUILD = 0
MENU_UCS_DIR = 1
MENU_UCSHELL_DIR = 2
MENU_MOONSHINE_DIR = 3
MENU_QUIT = 4
MENU_COUNT = 5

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

def draw_menu(stdscr, sel, ucs_dir, ucshell_dir, moonshine_dir, status):
    stdscr.erase()
    h, w = get_term_size()
    stdscr.addnstr(0, 0, "UCS Disk Image Builder", w - 1, curses.A_BOLD)
    stdscr.addnstr(1, 0, "up/down: move   enter: select   e: edit   q: quit",
                   w - 1, curses.A_DIM)

    labels = [
        "Build UCS disk image",
        f"UCS project folder: {ucs_dir}",
        f"UCShell folder:     {ucshell_dir}",
        f"Moonshine folder: {moonshine_dir}",
        "Quit",
    ]
    for i in range(MENU_COUNT):
        marker = "> " if i == sel else "  "
        attr = curses.A_REVERSE if i == sel else curses.A_NORMAL
        stdscr.addnstr(3 + i, 0, marker + labels[i], w - 1, attr)

    stdscr.addnstr(3 + MENU_COUNT + 1, 0, status, w - 1, curses.A_DIM)

def edit_path(stdscr, title, current):
    """Simple one-line path editor. Returns the new string or None on Esc."""
    curses.echo()
    safe_curs_set(1)
    stdscr.erase()
    h, w = get_term_size()
    stdscr.addnstr(0, 0, title, w - 1, curses.A_BOLD)
    stdscr.addnstr(1, 0, "(enter to accept, esc to cancel)", w - 1, curses.A_DIM)
    stdscr.addnstr(3, 0, "path: ", w - 1, curses.A_BOLD)
    stdscr.clrtoeol()

    buf = current
    stdscr.addnstr(3, 6, buf, w - 8)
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
            if len(buf) < w - 10:
                buf += chr(key)
        stdscr.move(3, 6)
        stdscr.clrtoeol()
        stdscr.addnstr(3, 6, buf, w - 8)
        stdscr.refresh()

    curses.noecho()
    safe_curs_set(0)
    return result

def build_image(stdscr, ucs_dir, ucshell_dir, moonshine_dir):
    """Run the UCS image build; show its output. Returns a status string."""
    # Remove any stale image so mkimage re-runs and prints the partition table.
    image_path = os.path.join(ucs_dir, "build", "ucs.img")
    if os.path.exists(image_path):
        os.remove(image_path)

    if not ucs_dir or not moonshine_dir:
        return "error: missing folder paths"
    cmd = ["make", "-C", ucs_dir, "image", f"MOONSHINE_DIR={moonshine_dir}"]

    stdscr.erase()
    stdscr.addnstr(0, 0, "Building UCS disk image...",
                   stdscr.getmaxyx()[1] - 1, curses.A_BOLD)
    stdscr.addnstr(1, 0, " ".join(cmd), stdscr.getmaxyx()[1] - 1, curses.A_DIM)
    stdscr.refresh()

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=600)
    except FileNotFoundError:
        return "error: 'make' not found"
    except subprocess.TimeoutExpired:
        return "error: build timed out"
    except OSError as e:
        return f"error: subprocess failed: {e}"

    out = (proc.stdout or "") + (proc.stderr or "")
    h, w = get_term_size()
    stdscr.erase()
    stdscr.addnstr(0, 0, "Build output (q to return):", w - 1, curses.A_BOLD)

    lines = out.splitlines()
    visible = lines[-(h - 3):] if len(lines) > h - 3 else lines
    for i, line in enumerate(visible):
        if i + 2 < h:
            stdscr.addnstr(2 + i, 0, line, w - 1)

    stdscr.refresh()
    while True:
        key = stdscr.getch()
        if key in (ord('q'), ord('Q'), 27):
            break

    if proc.returncode == 0:
        return "build: OK"
    return f"build: FAILED (exit {proc.returncode})"

def handle_resize(sig, frame):
    """Handle terminal resize signal."""
    # Just redraw the menu - curses will automatically update the size
    pass

def main(stdscr):
    safe_curs_set(0)
    stdscr.keypad(True)
    
    # Set up signal handler for terminal resize
    signal.signal(signal.SIGWINCH, handle_resize)
    
    ucs_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_UCS_DIR
    ucshell_dir = (sys.argv[2] if len(sys.argv) > 2
                   else DEFAULT_UCSHELL_DIR)
    moonshine_dir = (sys.argv[3] if len(sys.argv) > 3
                     else DEFAULT_MOONSHINE_DIR)
    sel = MENU_BUILD
    status = ""

    while True:
        draw_menu(stdscr, sel, ucs_dir, ucshell_dir, moonshine_dir, status)
        key = stdscr.getch()
        if key in (ord('q'), ord('Q')):
            break
        elif key == curses.KEY_UP or key == ord('k'):
            sel = (sel - 1) % MENU_COUNT
        elif key == curses.KEY_DOWN or key == ord('j'):
            sel = (sel + 1) % MENU_COUNT
        elif key in (curses.KEY_ENTER, 10, 13):
            if sel == MENU_BUILD:
                status = build_image(stdscr, ucs_dir, ucshell_dir,
                                     moonshine_dir)
            elif sel == MENU_UCS_DIR:
                new = edit_path(stdscr, "UCS project folder", ucs_dir)
                if new is not None:
                    ucs_dir = new
                status = ""
            elif sel == MENU_UCSHELL_DIR:
                new = edit_path(stdscr, "UCShell repo folder", ucshell_dir)
                if new is not None:
                    ucshell_dir = new
                status = ""
            elif sel == MENU_MOONSHINE_DIR:
                new = edit_path(stdscr, "Moonshine checkout folder",
                                moonshine_dir)
                if new is not None:
                    moonshine_dir = new
                status = ""
            elif sel == MENU_QUIT:
                break
        elif key in (ord('e'), ord('E')):
            if sel == MENU_UCS_DIR:
                new = edit_path(stdscr, "UCS project folder", ucs_dir)
                if new is not None:
                    ucs_dir = new
                status = ""
            elif sel == MENU_UCSHELL_DIR:
                new = edit_path(stdscr, "UCShell repo folder", ucshell_dir)
                if new is not None:
                    ucshell_dir = new
                status = ""
            elif sel == MENU_MOONSHINE_DIR:
                new = edit_path(stdscr, "Moonshine checkout folder",
                                moonshine_dir)
                if new is not None:
                    moonshine_dir = new
                status = ""

if __name__ == "__main__":
    curses.wrapper(main)