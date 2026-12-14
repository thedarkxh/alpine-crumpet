"""Pack a stock Echo Dot (C78MP8) boot_a.bin header + kernel with a custom ramdisk."""

import argparse
import os
from pathlib import Path
import struct

BOOT_MAX_SIZE = 0x0F40 * 4096  # 15,990,784 bytes (boot_a partition capacity)


def align_up(n: int, a: int) -> int:
    return (n + a - 1) & ~(a - 1)


def pack_boot_image(boot_orig_bytes: bytes, ramdisk_bytes: bytes) -> bytes:
    """Replace ramdisk in an Android boot image while preserving header, cmdline, and kernel."""
    if len(boot_orig_bytes) < 48:
        raise ValueError("Original boot image too small for Android boot header")

    magic, ksz, _kaddr, _rsz, _raddr, ssz, _saddr, _tags, pgsz, dt_sz, _unused = struct.unpack(
        "<8s10I", boot_orig_bytes[:48]
    )
    if magic != b"ANDROID!":
        raise ValueError(f"Bad Android boot magic: {magic!r}")
    if ssz != 0 or dt_sz != 0:
        raise ValueError(f"Unexpected second/dt sizes: ssz={ssz}, dt_sz={dt_sz}")

    k_aligned = align_up(ksz, pgsz)
    kernel = boot_orig_bytes[pgsz : pgsz + k_aligned]
    rd_aligned = ramdisk_bytes + b"\x00" * (align_up(len(ramdisk_bytes), pgsz) - len(ramdisk_bytes))

    hdr = bytearray(boot_orig_bytes[:pgsz])
    struct.pack_into("<I", hdr, 16, len(ramdisk_bytes))

    out = bytes(hdr) + kernel + rd_aligned
    if len(out) > BOOT_MAX_SIZE:
        raise ValueError(f"Image too large for boot_a ({len(out)} > {BOOT_MAX_SIZE} bytes)")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Pack a custom ramdisk into boot_a.bin")
    parser.add_argument("ramdisk", help="Path to compressed ramdisk (.cpio.gz)")
    parser.add_argument("output", help="Path to output boot image (.bin)")
    parser.add_argument(
        "--boot-orig",
        default=os.environ.get("CRUMPET_BOOT_ORIG", str(Path.home() / "dumps" / "boot_a.bin")),
        help="Path to stock boot_a.bin (default: $CRUMPET_BOOT_ORIG or ~/dumps/boot_a.bin)",
    )
    args = parser.parse_args()

    orig = Path(args.boot_orig).read_bytes()
    rd = Path(args.ramdisk).read_bytes()
    out = pack_boot_image(orig, rd)

    Path(args.output).write_bytes(out)
    print(f"Ramdisk: {len(rd)} bytes")
    print(f"Total:   {len(out)} / {BOOT_MAX_SIZE} bytes ({len(out) * 100 / BOOT_MAX_SIZE:.1f}%)")
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
