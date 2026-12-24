#!/usr/bin/env python3
"""
Automated build script for UCS with HDD partition support.

This script builds UCS (Unix Clone System) with support for HDD installation
using custom partition layouts (boot/kernel/system data/user data).

It handles:
1. Building Moonshine bootloader
2. Building the UCS kernel
3. Building the disk image with MBR partition table
4. Outputting a ready-to-use disk image

Usage:
    python3 build_ucs.py --ucs-dir DIR --moonshine-dir DIR --output PATH [options]
"""

import argparse
import subprocess
import sys
from pathlib import Path


def run_command(cmd, cwd=None, description=""):
    """Run a command and return success/failure."""
    formatted_cmd = " ".join(str(part) for part in cmd) if isinstance(cmd, list) else str(cmd)
    print(f"Running: {formatted_cmd}")
    if description:
        print(f"({description})")
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
        )
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr, end="")
        if result.returncode != 0:
            print(f"ERROR: Command failed with return code {result.returncode}")
            return False
        return True
    except Exception as e:
        print(f"EXCEPTION: {e}")
        return False


def build_moonshine(moonshine_dir: Path):
    """Build the Moonshine bootloader."""
    print("\n=== Building Moonshine bootloader ===")
    success = run_command(
        ["make", "all"],
        cwd=moonshine_dir,
        description="Building Moonshine",
    )
    if not success:
        print("Failed to build Moonshine!")
        return False
    print("Moonshine built successfully!")
    return True


def build_ucs_kernel(ucs_dir: Path):
    """Build the UCS kernel."""
    print("\n=== Building UCS kernel ===")
    success = run_command(
        ["make", "kernel"],
        cwd=ucs_dir,
        description="Building UCS kernel",
    )
    if not success:
        print("Failed to build UCS kernel!")
        return False
    print("UCS kernel built successfully!")
    return True


def build_disk_image(
    mkimage_script: Path,
    stage1_bin: Path,
    stage2_bin: Path,
    kernel_bin: Path,
    output_path: Path,
    kernel_part: int,
    sys_part: int,
    user_part: int,
):
    """Build the final disk image with partition table."""
    print("\n=== Building disk image with partition support ===")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        str(mkimage_script),
        "--stage1", str(stage1_bin),
        "--stage2", str(stage2_bin),
        "--kernel", str(kernel_bin),
        "--output", str(output_path),
        "--partition",
        "--kernel-part", str(kernel_part),
        "--sys-part", str(sys_part),
        "--user-part", str(user_part),
    ]

    success = run_command(cmd, description="Building disk image with partitions")
    if not success:
        print("Failed to build disk image!")
        return False

    print(f"Disk image built successfully: {output_path}")
    return True


def parse_args():
    parser = argparse.ArgumentParser(
        description="Automated build script for UCS with HDD partition support"
    )
    parser.add_argument(
        "--ucs-dir",
        type=Path,
        default=Path("ucs"),
        help="Path to UCS source directory (default: ./ucs)",
    )
    parser.add_argument(
        "--moonshine-dir",
        type=Path,
        default=Path("moonshine"),
        help="Path to Moonshine source directory (default: ./moonshine)",
    )
    parser.add_argument(
        "--mkimage",
        type=Path,
        default=None,
        help="Path to mkimage.py (default: <moonshine-dir>/tools/mkimage.py)",
    )
    parser.add_argument(
        "--stage1",
        type=Path,
        default=None,
        help="Path to stage1.bin (default: <moonshine-dir>/build/stage1.bin)",
    )
    parser.add_argument(
        "--stage2",
        type=Path,
        default=None,
        help="Path to stage2.bin (default: <moonshine-dir>/build/stage2.bin)",
    )
    parser.add_argument(
        "--kernel",
        type=Path,
        default=None,
        help="Path to kernel.bin (default: <ucs-dir>/build/kernel.bin)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("build/ucs-part.img"),
        help="Output disk image path (default: build/ucs-part.img)",
    )
    parser.add_argument(
        "--kernel-part",
        type=int,
        default=1,
        help="MBR partition number for kernel (default: 1)",
    )
    parser.add_argument(
        "--sys-part",
        type=int,
        default=2,
        help="MBR partition number for system data (default: 2)",
    )
    parser.add_argument(
        "--user-part",
        type=int,
        default=3,
        help="MBR partition number for user data (default: 3)",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    ucs_dir = args.ucs_dir.resolve()
    moonshine_dir = args.moonshine_dir.resolve()
    output_path = args.output.resolve()

    mkimage_script = (
        args.mkimage.resolve()
        if args.mkimage is not None
        else (moonshine_dir / "tools" / "mkimage.py").resolve()
    )
    stage1_bin = (
        args.stage1.resolve()
        if args.stage1 is not None
        else (moonshine_dir / "build" / "stage1.bin").resolve()
    )
    stage2_bin = (
        args.stage2.resolve()
        if args.stage2 is not None
        else (moonshine_dir / "build" / "stage2.bin").resolve()
    )
    kernel_bin = (
        args.kernel.resolve()
        if args.kernel is not None
        else (ucs_dir / "build" / "kernel.bin").resolve()
    )

    # Validate directories and script paths
    if not ucs_dir.is_dir():
        print(f"ERROR: UCS directory not found: {ucs_dir}")
        sys.exit(1)
    if not moonshine_dir.is_dir():
        print(f"ERROR: Moonshine directory not found: {moonshine_dir}")
        sys.exit(1)
    if not mkimage_script.is_file():
        print(f"ERROR: mkimage.py not found: {mkimage_script}")
        sys.exit(1)

    # Step 1: Build Moonshine
    if not build_moonshine(moonshine_dir):
        sys.exit(1)

    # Step 2: Build UCS kernel
    if not build_ucs_kernel(ucs_dir):
        sys.exit(1)

    # Verify expected binaries exist before packaging
    for artifact in (stage1_bin, stage2_bin, kernel_bin):
        if not artifact.is_file():
            print(f"ERROR: Expected build artifact not found: {artifact}")
            sys.exit(1)

    # Step 3: Build disk image with partition support
    if not build_disk_image(
        mkimage_script=mkimage_script,
        stage1_bin=stage1_bin,
        stage2_bin=stage2_bin,
        kernel_bin=kernel_bin,
        output_path=output_path,
        kernel_part=args.kernel_part,
        sys_part=args.sys_part,
        user_part=args.user_part,
    ):
        sys.exit(1)

    print("\n" + "=" * 50)
    print("BUILD COMPLETE!")
    print("=" * 50)
    print(f"\nOutput: {output_path}")
    print("\nPartition layout:")
    print(f"  Partition 1 (kernel):    MBR partition {args.kernel_part}")
    print(f"  Partition 2 (system):    MBR partition {args.sys_part}")
    print(f"  Partition 3 (user data): MBR partition {args.user_part}")
    print("\nThe disk image is ready for writing to HDD or USB.")
    print("The bootloader will auto-detect partitions and load kernel accordingly.")


if __name__ == "__main__":
    main()
