"""Flash and GPDR-verify a custom boot image into Echo Dot (C78MP8) boot_a via SRAM stub."""

import argparse
from pathlib import Path

from .common import (
    connect_sram_stub,
    gpdr_read_data_page,
    gper_erase_block,
    gpwr_write_page,
    load_seed_table,
    resolve_preloader,
)

BOOT_A_START_PAGE = 0x1300
BOOT_A_PAGES = 0x0F40
PAGES_PER_BLOCK = 64
DIAG_BLOCK_PAGE = 0x2100


def main() -> None:
    parser = argparse.ArgumentParser(description="Flash and verify boot_a on Echo Dot 3rd Gen")
    parser.add_argument("image", help="Path to boot_a image (.bin)")
    parser.add_argument("--preloader", help="Path to preloader_crumpet.bin")
    parser.add_argument("--mtkclient", help="Path to mtkclient checkout")
    parser.add_argument(
        "--skip-diag-erase",
        action="store_true",
        help="Do not erase the diagnostic block at page 0x2100 after flashing",
    )
    args = parser.parse_args()

    preloader = resolve_preloader(args.preloader)
    seeds = load_seed_table(preloader)
    data = Path(args.image).read_bytes()

    pad = (-len(data)) % 4096
    data_padded = data + b"\xff" * pad
    num_pages = len(data_padded) // 4096
    if num_pages > BOOT_A_PAGES:
        raise ValueError(f"Image too large: {num_pages} > {BOOT_A_PAGES} pages")
    num_blocks = (num_pages + PAGES_PER_BLOCK - 1) // PAGES_PER_BLOCK

    xflash = connect_sram_stub(preloader, args.mtkclient)
    print(f"SRAM NAND server LIVE. Flashing {num_pages} pages ({num_blocks} blocks) to boot_a...")

    for b in range(num_blocks):
        blk_page = BOOT_A_START_PAGE + b * PAGES_PER_BLOCK
        p_end = min(PAGES_PER_BLOCK, num_pages - b * PAGES_PER_BLOCK)
        verified = False
        for attempt in range(3):
            gper_erase_block(xflash, blk_page)
            for p_off in range(p_end):
                page = blk_page + p_off
                idx = b * PAGES_PER_BLOCK + p_off
                chunk = data_padded[idx * 4096 : (idx + 1) * 4096]
                seed = seeds[page % 64]
                enc_cfg = 1 | ((seed & 0x7FFF) << 1)
                gpwr_write_page(xflash, page, chunk, enc_cfg)

            ok = True
            for p_off in range(p_end):
                page = blk_page + p_off
                idx = b * PAGES_PER_BLOCK + p_off
                seed = seeds[page % 64]
                dec_cfg = (1 << 16) | ((seed & 0x7FFF) << 17)
                page_data = gpdr_read_data_page(xflash, page, dec_cfg)
                if page_data != data_padded[idx * 4096 : (idx + 1) * 4096]:
                    print(
                        f"Block {b + 1} page {page} mismatch on attempt {attempt + 1}, retrying...",
                        flush=True,
                    )
                    ok = False
                    break
            if ok:
                verified = True
                break
        if not verified:
            raise RuntimeError(f"Block {b + 1} failed verification after 3 attempts")

        if (b + 1) % 10 == 0 or b + 1 == num_blocks:
            print(f"Flashed & verified block {b + 1}/{num_blocks} (page {blk_page:#x})", flush=True)

    if not args.skip_diag_erase:
        gper_erase_block(xflash, DIAG_BLOCK_PAGE)

    print("FLASH + VERIFY 100% PASSED! Power-cycle into BootROM and run tethered_boot.py.")


if __name__ == "__main__":
    main()
