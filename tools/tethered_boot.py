"""Unified tethered BootROM -> Preloader -> LK patcher for Echo Dot 3rd Gen (C78MP8)."""

import argparse
from pathlib import Path

from .common import connect_brom_mtk, resolve_preloader
from .thumb_asm import enc_bl, enc_movt, enc_movw

PRELOADER_LOAD_ADDR = 0x00200D00
PRELOADER_JUMP_ADDR = 0x00201000
CAVE_FILE_OFFSET = 0x1B970
CAVE_MAX_SIZE = 220

CMDLINE_FULL = b"selinux=0 panic=5 initcall_blacklist=mtk_wdt_init,mtk_wdt_driver_init\x00"
CMDLINE_NO_BLACKLIST = b"selinux=0 panic=5\x00"


def _emit_strh(cave: bytearray, addr: int, val16: int) -> None:
    cave += enc_movw(2, addr & 0xFFFF) + enc_movt(2, addr >> 16)
    cave += enc_movw(3, val16)
    cave += bytes.fromhex("138007ee3e2f")  # strh r3, [r2]; dccimvac


def _emit_str32(cave: bytearray, addr: int, val32: int) -> None:
    cave += enc_movw(2, addr & 0xFFFF) + enc_movt(2, addr >> 16)
    cave += enc_movw(3, val32 & 0xFFFF) + enc_movt(3, val32 >> 16)
    cave += bytes.fromhex("136007ee3e2f")  # str r3, [r2]; dccimvac


def build_patched_preloader(preloader_bytes: bytes, mode: str = "full") -> bytes:
    """Apply Preloader + LK runtime patches for the requested boot/probe mode."""
    if len(preloader_bytes) < CAVE_FILE_OFFSET + CAVE_MAX_SIZE:
        raise ValueError(f"Preloader too small ({len(preloader_bytes)} bytes)")

    pl = bytearray(preloader_bytes)

    # Force Preloader active_slot = 0 (lk_a): 0x014b4 mov r0, r5 -> movs r0, #0
    pl[0x014B4:0x014B6] = bytes.fromhex("0020")
    # Hook after sec_verify completes normally: 0x0020f8ec -> bl cave (0x0021c670)
    pl[0x0EBEC:0x0EBF0] = enc_bl(0x0020F8EC, 0x0021C670)

    cave = bytearray()

    # Always force lk_a active_slot = 0 (boot_a): 0x41e0ee20 -> movs r0, #0
    _emit_strh(cave, 0x41E0EE20, 0x2000)

    if mode != "stock-a":
        if mode in ("full", "wdt-only", "wdt-1598", "probe-jump", "probe-d8a4", "probe-abort"):
            # Disable lk_a mtk_wdt_init() @ 0x41e12d5c -> b.w #0x41e12d1c (mtk_wdt_disable)
            _emit_str32(cave, 0x41E12D5C, 0xBFDEF7FF)

        if mode in ("full", "bypass-1d06", "wdt-1598", "probe-jump", "probe-d8a4", "probe-abort"):
            # Bypass sha256(boot_hdr) memcmp @ 0x41e11d06: cbz -> b +0x10
            _emit_strh(cave, 0x41E11D06, 0xE006)

        if mode in ("full", "wdt-1598", "probe-jump", "probe-d8a4", "probe-abort"):
            # Bypass amzn_image_verify fail @ 0x41e11598: movs r0, #0; b #0x41e1159e (g_boot_state=0)
            _emit_str32(cave, 0x41E11598, 0xE0002000)

        # Optional 4-byte-aligned LK execution probes -> mtk_wdt_sw_reset (0x41e12de0)
        if mode == "probe-jump":
            # 0x41e1d278 (ldr r5, [sp,#0x18]; blx r5) -> b.w #0x41e12de0 (0xf7f5bd92)
            _emit_str32(cave, 0x41E1D278, 0xF7F5BD92)
        elif mode == "probe-d8a4":
            # 0x41e1d8a4 (bl boot_linux) -> b.w #0x41e12de0 (0xf7f5ba9c)
            _emit_str32(cave, 0x41E1D8A4, 0xF7F5BA9C)
        elif mode == "probe-abort":
            # 0x41e1d304 -> b.w #0x41e12de0 (0xf7f5bd4c)
            _emit_str32(cave, 0x41E1D304, 0xF7F5BD4C)

    cmdline_bytes = b""
    if mode == "full":
        cmdline_bytes = CMDLINE_FULL
    elif mode in ("cmdline-only", "wdt-1598", "probe-jump", "probe-d8a4", "probe-abort"):
        cmdline_bytes = CMDLINE_NO_BLACKLIST

    adr_pos = None
    if cmdline_bytes:
        cave += enc_movw(2, 0x4599) + enc_movt(2, 0x41E3)
        adr_pos = len(cave)
        cave += bytes.fromhex("00a1")  # adr r1, #imm (patched below)
        cave += enc_movw(0, len(cmdline_bytes))
        cave += bytes.fromhex("11f8013b02f8013b0138f9d1")
        cave += enc_movw(2, 0x4599) + enc_movt(2, 0x41E3)
        cave += bytes.fromhex("07ee3e2f203207ee3e2f203207ee3e2f")

    # ICIALLU + DSB + ISB + mov r0, r7 + bx lr
    cave += bytes.fromhex("002007ee150fbff34f8fbff36f8f38467047")

    if adr_pos is not None:
        while len(cave) % 4 != 0:
            cave.append(0x00)
        str_off = len(cave)
        pc_adr = (adr_pos + 4) & ~3
        imm8 = (str_off - pc_adr) >> 2
        if not (0 <= imm8 < 256):
            raise ValueError(f"ADR immediate out of range: {imm8}")
        cave[adr_pos] = imm8
        cave += cmdline_bytes

    if len(cave) > CAVE_MAX_SIZE:
        raise ValueError(f"Cave payload too large ({len(cave)} > {CAVE_MAX_SIZE} bytes)")

    pl[CAVE_FILE_OFFSET : CAVE_FILE_OFFSET + len(cave)] = cave
    return bytes(pl)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tethered Preloader -> LK booter for C78MP8")
    parser.add_argument(
        "--mode",
        choices=[
            "full",
            "stock-a",
            "cmdline-only",
            "wdt-only",
            "bypass-1d06",
            "wdt-1598",
            "probe-jump",
            "probe-d8a4",
            "probe-abort",
        ],
        default="full",
        help="Patch/probe profile to inject into LK (default: full)",
    )
    parser.add_argument("--preloader", help="Path to preloader_crumpet.bin")
    parser.add_argument("--mtkclient", help="Path to mtkclient checkout")
    args = parser.parse_args()

    preloader_path = resolve_preloader(args.preloader)
    pl_patched = build_patched_preloader(Path(preloader_path).read_bytes(), mode=args.mode)

    mtk, _ = connect_brom_mtk(preloader_path, args.mtkclient)
    print(
        f"Uploading patched Preloader (mode={args.mode}, {len(pl_patched)} bytes) "
        f"to {PRELOADER_LOAD_ADDR:#010x}...",
        flush=True,
    )
    if not mtk.preloader.send_da(PRELOADER_LOAD_ADDR, len(pl_patched), 0, pl_patched):
        raise RuntimeError("send_da failed")
    print(f"Jumping to patched Preloader at {PRELOADER_JUMP_ADDR:#010x}...", flush=True)
    if not mtk.preloader.jump_da(PRELOADER_JUMP_ADDR):
        raise RuntimeError("jump_da failed")
    print("Tethered boot handoff succeeded! Device should now boot LK -> boot_a.", flush=True)


if __name__ == "__main__":
    main()
