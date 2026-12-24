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
    python3 build_ucs.py [--ucs-dir DIR] [--moonshine-dir DIR] [--output PATH]

Defaults:
    --ucs-dir: current working directory's parent /UCS
    --moonshine-dir: cwd /moonshine
    --output: build/ucs-part.img
"""

import argparse
import subprocess
import sys
import os
from pathlib import Path


def run_command(cmd, cwd=None, description=""):
    """Run a command and return success/failure."""
    print(f"Running: {' '.join(cmd) if isinstance(cmd, list) else cmd}")
    print(f"({description})")
    try:
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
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


def find_project_root(start_dir):
    """Find the project root by looking for Makefile or known markers."""
    current = Path(start_dir).resolve()
    for _ in range(10):  # safety limit
        if (current / "Makefile").exists():
            return str(current)
        if (current / ".." / "Makefile").exists():
            return str(current.parent)
        current = current.parent
    return str(start_dir)


def build_moonshine(moonshine_dir):
    """Build the Moonshine bootloader."""
    print("\n=== Building Moonshine bootloader ===")
    success = run_command(
        ["make", "all"],
        cwd=moonshine_dir,
        description="Building Moonshine"
    )
    if not success:
        print("Failed to build Moonshine!")
        return False
    print("Moonshine built successfully!")
    return True


def build_ucs_kernel(ucs_dir):
    """Build the UCS kernel."""
    print("\n=== Building UCS kernel ===")
    success = run_command(
        ["make", "kernel"],
        cwd=ucs_dir,
        description="Building UCS kernel"
    )
    if not success:
        print("Failed to build UCS kernel!")
        return False
    print("UCS kernel built successfully!")
    return True


def build_disk_image(ucs_dir, moonshine_dir, output_path, kernel_part, sys_part, user_part):
    """Build the final disk image with partition table."""
    print("\n=== Building disk image with partition support ===")

    # First ensure moonshine is built (in case it wasn't)
    run_command(
        ["make", "all"],
        cwd=moonshine_dir,
        description="Ensuring Moonshine is built"
    )

    # Run mkimage.py with partition support
    cmd = [
        "python3",
        f"{moonshine_dir}/tools/mkimage.py",
        "--stage1", f"{moonshine_dir}/build/stage1.bin",
        "--stage2", f"{moonshine_dir}/build/stage2.bin",
        "--kernel", f"{ucs_dir}/build/kernel.bin",
        "--output", output_path,
        "--partition",
        f"--kernel-part", str(kernel_part),
        f"--sys-part", str(sys_part),
        f"--user-part", str(user_part),
    ]

    success = run_command(cmd, description="Building disk image with partitions")
    if not success:
        print("Failed to build disk image!")
        return False

    print(f"Disk image built successfully: {output_path}")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Automated build script for UCS with HDD partition support"
    )
    parser.add_argument(
        "--ucs-dir",
        default=None,
        help="Path to UCS code directory (default: auto-detect from cwd)"
    )
    parser.add_argument(
        "--moonshine-dir",
        default=None,
        help="Path to Moonshine code directory (default: auto-detect from cwd)"
    )
    parser.add_argument(
        "--output",
        default="build/ucs-part.img",
        help="Output disk image path (default: build/ucs-part.img)"
    )
    parser.add_argument(
        "--kernel-part",
        type=int, default=1,
        help="MBR partition number for kernel (default: 1)"
    )
    parser.add_argument(
        "--sys-part",
        type=int, default=2,
        help="MBR partition number for system data (default: 2)"
    )
    parser.add_argument(
        "--user-part",
        type=int, default=3,
        help="MBR partition number for user data (default: 3)"
    )

    args = parser.parse_args()

    # Auto-detect project roots if not specified
    if args.ucs_dir is None:
        args.ucs_dir = find_project_root(os.getcwd())
    if args.moonshine_dir is None:
        args.moonshine_dir = os.path.join(args.ucs_dir, "moonshine")

    ucs_dir = os.path.abspath(args.ucs_dir)
    moonshine_dir = os.path.abspath(args.moonshine_dir)
    output_path = os.path.abspath(args.output)

    # Validate directories exist
    if not os.path.isdir(ucs_dir):
        print(f"ERROR: UCS directory not found: {ucs_dir}")
        sys.exit(1)
    if not os.path.isdir(moonshine_dir):
        print(f"ERROR: Moonshine directory not found: {moonshine_dir}")
        sys.exit(1)

    # Step 1: Build Moonshine
    if not build_moonshine(moonshine_dir):
        sys.exit(1)

    # Step 2: Build UCS kernel
    if not build_ucs_kernel(ucs_dir):
        sys.exit(1)

    # Step 3: Build disk image with partition support
    if not build_disk_image(ucs_dir, moonshine_dir, output_path, args.kernel_part, args.sys_part, args.user_part):
        sys.exit(1)

    print("\n" + "=" * 50)
    print("BUILD COMPLETE!")
    print("=" * 50)
    print(f"\nOutput: {output_path}")
    print(f"\nPartition layout:")
    print(f"  Partition 1 (kernel):   MBR partition {args.kernel_part}")
    print(f"  Partition 2 (system):   MBR partition {args.sys_part}")
    print(f"  Partition 3 (user data): MBR partition {args.user_part}")
    print(f"\nThe disk image is ready for writing to HDD or USB.")
    print(f"The bootloader will auto-detect partitions and load kernel accordingly.")


if __name__ == "__main__":
    main()