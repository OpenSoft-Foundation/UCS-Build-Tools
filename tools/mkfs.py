#!/usr/bin/env python3
"""Write a simple directory table into the system partition of a UCS image.

Usage: mkfs.py  [entry ...]

Each argument is like "kernel/d" (directory) or "README.md/f" (file).
The table is written into the first sector of the system partition
(the first non-kernel MBR partition).
"""
import struct
import sys

MBR_PART_TABLE_OFF = 446


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: mkfs.py  [entry ...]", file=sys.stderr)
        return 1
    image_path = sys.argv[1]
    entries = sys.argv[2:]

    with open(image_path, "rb") as f:
        data = bytearray(f.read())

    start_lba = None
    for i in range(4):
        off = MBR_PART_TABLE_OFF + 16 * i
        entry = data[off:off + 16]
        if not any(entry):
            continue
        s = struct.unpack_from("<I", entry, 8)[0]
        nsec = struct.unpack_from("<I", entry, 12)[0]
        if s != 33:  # kernel partition starts at LBA 33
            start_lba = s
            break

    if start_lba is None:
        print("mkfs: no system partition found", file=sys.stderr)
        return 1

    sector_off = start_lba * 512
    lines = []
    for e in entries:
        parts = e.split("/")
        name = parts[0]
        ftype = "d" if name.endswith("/") else "f"
        name = name.rstrip("/")
        lines.append(f"{name} {ftype}")
    block = ("\n".join(lines) + "\n").encode()
    block = block[:512].ljust(512, b"\x00")
    data[sector_off:sector_off + 512] = block

    with open(image_path, "wb") as f:
        f.write(data)

    print(f"mkfs: wrote {len(lines)} entries to system partition at LBA {start_lba}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
