#!/usr/bin/env python3
"""Write a real UCS filesystem into the system data partition of a UCS image.

Usage: mkfs.py  <image>  <source_dir>

The system partition gets a tree of 512-byte directory blocks:
  - Each block holds up to 16 entries of 32 bytes:
      name[20], type('f'|'d'), pad[3], start_sector(u32), size_bytes(u32)
  - The root directory is always sector 0 of the partition.
  - For type='f', start_sector is the first data sector relative to the
    partition start and size_bytes is the file length.
  - For type='d', start_sector points at that directory's block and
    size_bytes is 0.
  - File data and subdirectory blocks are allocated consecutively from
    partition sector 1 onward.

The source directory is written recursively, so subdirectories such as
source_dir/bin become /bin in the image.
"""
import struct
import sys
from pathlib import Path

SECTOR = 512
ENTRY_SIZE = 32
ENTRIES_PER_SECTOR = SECTOR // ENTRY_SIZE  # 16
NAME_LEN = 20

MBR_PART_TABLE_OFF = 446


class FilesystemBuilder:
    def __init__(self, data: bytearray, start_lba: int,
                 part_sectors: int) -> None:
        self.data = data
        self.start_lba = start_lba
        self.part_sectors = part_sectors
        self.cursor = 1
        self.directory_blocks: list[tuple[int, bytes]] = []
        self.file_data: list[tuple[int, bytes]] = []
        self.file_count = 0
        self.dir_count = 0

    def add_directory(self, source: Path, block_sector: int) -> None:
        entries = sorted(source.iterdir(), key=lambda p: p.name)
        if len(entries) > ENTRIES_PER_SECTOR:
            sys.exit(
                f"mkfs: directory {source} has {len(entries)} entries "
                f"(max {ENTRIES_PER_SECTOR})"
            )

        block = bytearray(SECTOR)
        for i, child in enumerate(entries):
            raw_name = child.name.encode()
            if len(raw_name) >= NAME_LEN:
                sys.exit(
                    f"mkfs: name too long (max {NAME_LEN - 1} bytes): "
                    f"{child.name}"
                )

            if child.is_dir():
                child_sector = self.cursor
                self.cursor += 1
                self.dir_count += 1
                self.add_directory(child, child_sector)
                struct.pack_into(
                    "<20sB3sII", block, i * ENTRY_SIZE,
                    raw_name, ord('d'), b"\x00\x00\x00",
                    child_sector, 0,
                )
            elif child.is_file():
                content = child.read_bytes()
                start = self.cursor
                self.cursor += (len(content) + SECTOR - 1) // SECTOR
                self.file_data.append((start, content))
                self.file_count += 1
                struct.pack_into(
                    "<20sB3sII", block, i * ENTRY_SIZE,
                    raw_name, ord('f'), b"\x00\x00\x00",
                    start, len(content),
                )
            else:
                sys.exit(f"mkfs: unsupported file type: {child}")

        self.directory_blocks.append((block_sector, bytes(block)))

    def write(self) -> None:
        for block_sector, block in self.directory_blocks:
            off = (self.start_lba + block_sector) * SECTOR
            self.data[off:off + SECTOR] = block

        for start_sector, content in self.file_data:
            off = (self.start_lba + start_sector) * SECTOR
            self.data[off:off + len(content)] = content


def main() -> int:
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} <image> <source_dir>", file=sys.stderr)
        return 1

    image_path = Path(sys.argv[1])
    source_dir = Path(sys.argv[2])
    if not source_dir.is_dir():
        sys.exit(f"mkfs: source directory not found: {source_dir}")

    # Read image
    try:
        data = bytearray(image_path.read_bytes())
    except FileNotFoundError:
        sys.exit(f"error: image file not found: {image_path}")
    except OSError as e:
        sys.exit(f"error: cannot read image: {e}")

    # Find system partition start LBA and size from MBR
    start_lba = None
    part_sectors = None
    for i in range(4):
        off = MBR_PART_TABLE_OFF + 16 * i
        entry = data[off:off + 16]
        if not any(entry):
            continue
        s, n = struct.unpack_from("<II", entry, 8)
        if s != 33:  # skip kernel partition (starts at LBA 33)
            start_lba = s
            part_sectors = n
            break

    if start_lba is None or part_sectors is None:
        sys.exit("mkfs: no system partition found")
    if part_sectors == 0:
        sys.exit("mkfs: system partition has zero sectors")

    builder = FilesystemBuilder(data, start_lba, part_sectors)
    builder.add_directory(source_dir, 0)

    if builder.cursor > part_sectors:
        sys.exit(
            f"mkfs: filesystem needs {builder.cursor} sectors, "
            f"system partition has {part_sectors}"
        )

    builder.write()

    try:
        image_path.write_bytes(data)
    except OSError as ex:
        sys.exit(f"error: cannot write image: {ex}")

    print(
        f"mkfs: wrote {builder.file_count} files and {builder.dir_count} "
        f"directories to system partition at LBA {start_lba}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
