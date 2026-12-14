"""Unified NAND & DRAM diagnostic reader over the SRAM stub."""

import argparse
from pathlib import Path

from .common import (
    connect_sram_stub,
    gpdr_read_data_page,
    gpdr_read_raw_page,
    load_seed_table,
    peek_range,
    resolve_preloader,
)


def cmd_reserve3(xflash, start_page: int, count: int) -> None:
    print(f"Reading reserve3 raw pages {start_page:#06x}..{start_page + count:#06x}...")
    for page in range(start_page, start_page + count):
        buf = gpdr_read_raw_page(xflash, page, dec_cfg=0)
        non_ff = sum(1 for b in buf if b != 0xFF)
        print(f"Page {page:#06x}: non-0xFF={non_ff}/4352, head={buf[:32].hex()}")


def cmd_boot_diag(xflash, seeds: tuple[int, ...], out_dir: Path) -> None:
    print("Reading boot_a diag (0x2100..0x2110) and reserve3 (0x0C40..0x0C50)...")
    raw_out = bytearray()
    dec_out = bytearray()
    for base in (0x2100, 0x0C40):
        for page in range(base, base + 16):
            d0 = gpdr_read_data_page(xflash, page, dec_cfg=0)
            seed = seeds[page % 64]
            d1 = gpdr_read_data_page(xflash, page, dec_cfg=(1 << 16) | ((seed & 0x7FFF) << 17))
            raw_out.extend(d0)
            dec_out.extend(d1)
            if d0[:4] != b"\xff\xff\xff\xff":
                print(f"Page {page:#06x} raw0: {d0[:80]!r}")
            if d1[:4] != b"\xff\xff\xff\xff":
                print(f"Page {page:#06x} dec1: {d1[:80]!r}")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "diag_raw0.bin").write_bytes(bytes(raw_out))
    (out_dir / "diag_dec1.bin").write_bytes(bytes(dec_out))
    print(f"Saved diag_raw0.bin and diag_dec1.bin to {out_dir}")


def cmd_ram_console(xflash, out_path: Path) -> None:
    print("Reading ram_console (0x44400000, 16KB) and pstore (0x44410000, 8KB)...")
    d0 = peek_range(xflash, 0x44400000, 0x4000)
    d1 = peek_range(xflash, 0x44410000, 0x2000)
    out_path.write_bytes(d0 + d1)
    print(f"Saved {out_path} ({len(d0) + len(d1)} bytes)")
    for name, data in (("ram_console", d0), ("pstore", d1)):
        print(f"=== {name} head: {data[:32].hex()} ===")
        text = data.decode("latin1", errors="ignore")
        lines = [line for line in text.splitlines() if sum(32 <= ord(c) < 127 for c in line) > 10]
        print(f"Printable lines: {len(lines)}")
        for line in lines[-40:]:
            print(line[:140])


def main() -> None:
    parser = argparse.ArgumentParser(description="Read NAND/DRAM diagnostics via SRAM stub")
    parser.add_argument(
        "--target",
        choices=["reserve3", "boot-diag", "ram-console"],
        default="boot-diag",
        help="Diagnostic target to inspect",
    )
    parser.add_argument("--preloader", help="Path to preloader_crumpet.bin")
    parser.add_argument("--mtkclient", help="Path to mtkclient checkout")
    parser.add_argument("--out-dir", default="/tmp", help="Directory for output dumps")
    args = parser.parse_args()

    preloader = resolve_preloader(args.preloader)
    seeds = load_seed_table(preloader)
    xflash = connect_sram_stub(preloader, args.mtkclient)

    if args.target == "reserve3":
        cmd_reserve3(xflash, 0x0C40, 4)
    elif args.target == "boot-diag":
        cmd_boot_diag(xflash, seeds, Path(args.out_dir))
    else:
        cmd_ram_console(xflash, Path(args.out_dir) / "ram_console.bin")


if __name__ == "__main__":
    main()
