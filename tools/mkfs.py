#!/usr/bin/env python3
"""Write a real UCS filesystem into the system data partition of a UCS image.

Usage: mkfs.py  <image>  <source_dir>

The system partition (first non-kernel MBR partition) gets:
  - Sector 0 (512 bytes): root directory block with 32-byte entries:
      name[20], type('f'|'d'), pad[3], start_sector(u32), size_bytes(u32)
  - File data: each file's content is written to consecutive 512-byte
    sectors starting at system partition sector 1 (offset 1).
  - For each file, the directory entry records type='f',
    start_sector = offset relative to partition start, size_bytes = file size.

Subdirectories are not supported (flat namespace); all entries in the
source_dir are top-level files.
"""
import struct
import sys
from pathlib import Path

SECTOR = 512
ENTRY_SIZE = 32
ENTRIES_PER_SECTOR = SECTOR // ENTRY_SIZE  # 16

MBR_PART_TABLE_OFF = 446


def main() -> int:
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} <image> <source_dir>", file=sys.stderr)
        return 1

    image_path = Path(sys.argv[1])
    source_dir = Path(sys.argv[2])

    # Read image
    try:
        data = bytearray(image_path.read_bytes())
    except FileNotFoundError:
        sys.exit(f"error: image file not found: {image_path}")
    except OSError as e:
        sys.exit(f"error: cannot read image: {e}")

    # Find system partition start LBA from MBR
    start_lba = None
    for i in range(4):
        off = MBR_PART_TABLE_OFF + 16 * i
        entry = data[off:off + 16]
        if not any(entry):
            continue
        s = struct.unpack_from("<I", entry, 8)[0]
        if s != 33:  # skip kernel partition (starts at LBA 33)
            start_lba = s
            break

    if start_lba is None:
        sys.exit("mkfs: no system partition found")

    # Collect files (top-level only)
    files = sorted(p for p in source_dir.iterdir() if p.is_file())

    # Build root dir block (512 bytes)
    block = bytearray(SECTOR)
    entries = []

    # Assign file data sectors starting at offset 1
    cursor = 1
    for f in files:
        content = f.read_bytes()
        start = cursor
        # pad content to sector boundary in image
        padded = content + b"\x00" * (SECTOR - (len(content) % SECTOR))
        if len(padded) < SECTOR:
            padded = padded + b"\x00" * (SECTOR - len(padded))
        entries.append({
            "name": f.name,
            "start_sector": start,
            "size": len(content),
        })
        cursor += (len(content) + SECTOR - 1) // SECTOR

    # Write entries into block (16 entries of 32 bytes)
    for i, e in enumerate(entries):
        name = e["name"].encode()
        if len(name) > 20:
            sys.exit(f"mkfs: file name too long (max 20 chars): {e['name']}")
        struct.pack_into("<20sB3sII", block, i * ENTRY_SIZE,
                         name, ord('f'), b"\x00\x00\x00", e["start_sector"], e["size"])

    # Write root dir block into image at system partition sector 0
    data[start_lba * SECTOR:start_lba * SECTOR + SECTOR] = block

    # Write file data
    for e in entries:
        f = source_dir / e["name"]
        content = f.read_bytes()
        off = (start_lba + e["start_sector"]) * SECTOR
        data[off:off + len(content)] = content

    try:
        image_path.write_bytes(data)
    except OSError as ex:
        sys.exit(f"error: cannot write image: {ex}")

    print(f"mkfs: wrote {len(entries)} file entries to system partition at LBA {start_lba}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
