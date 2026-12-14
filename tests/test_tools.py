"""Unit tests for alpine-crumpet host tooling (hardware-free synthetic checks)."""

import struct
import unittest

from tools.build_boot_img import align_up, pack_boot_image
from tools.sram_nand_dumper import build_dumper_stub
from tools.tethered_boot import CAVE_FILE_OFFSET, CAVE_MAX_SIZE, build_patched_preloader
from tools.thumb_asm import enc_bl, enc_movt, enc_movw


class TestThumbAsm(unittest.TestCase):
    def test_movw_movt(self) -> None:
        # movw r3, #0x2000 -> 0xF242 0x0300 (little-endian: 42 f2 00 03)
        self.assertEqual(enc_movw(3, 0x2000), bytes.fromhex("42f20003"))
        # movt r2, #0x41E1 -> 0xF2C4 0x12E1 (little-endian: c4 f2 e1 12)
        self.assertEqual(enc_movt(2, 0x41E1), bytes.fromhex("c4f2e112"))

    def test_bl_roundtrip_range(self) -> None:
        bl_bytes = enc_bl(0x0020F8EC, 0x0021C670)
        self.assertEqual(len(bl_bytes), 4)
        with self.assertRaises(ValueError):
            enc_bl(0x00200000, 0x04000000)


class TestBootImagePacker(unittest.TestCase):
    def test_align_up(self) -> None:
        self.assertEqual(align_up(2049, 2048), 4096)
        self.assertEqual(align_up(2048, 2048), 2048)

    def test_pack_boot_image_updates_ramdisk_size(self) -> None:
        pgsz = 2048
        ksz = 2500
        hdr = bytearray(pgsz)
        struct.pack_into("<8s10I", hdr, 0, b"ANDROID!", ksz, 0x40008000, 100, 0x44000000, 0, 0, 0x4E000000, pgsz, 0, 0)
        orig = bytes(hdr) + b"K" * align_up(ksz, pgsz) + b"R" * pgsz
        new_rd = b"NEW_RAMDISK_DATA"
        packed = pack_boot_image(orig, new_rd)
        _, out_ksz, _, out_rsz, *_ = struct.unpack("<8s10I", packed[:48])
        self.assertEqual(out_ksz, ksz)
        self.assertEqual(out_rsz, len(new_rd))
        self.assertEqual(len(packed), pgsz + align_up(ksz, pgsz) + align_up(len(new_rd), pgsz))


class TestTetheredBootPatcher(unittest.TestCase):
    def test_all_modes_build_within_cave_limit(self) -> None:
        dummy_pl = b"\x00" * (CAVE_FILE_OFFSET + CAVE_MAX_SIZE + 64)
        modes = [
            "full",
            "stock-a",
            "cmdline-only",
            "wdt-only",
            "bypass-1d06",
            "wdt-1598",
            "probe-jump",
            "probe-d8a4",
            "probe-abort",
        ]
        for mode in modes:
            with self.subTest(mode=mode):
                patched = build_patched_preloader(dummy_pl, mode=mode)
                self.assertEqual(len(patched), len(dummy_pl))
                self.assertEqual(patched[0x014B4:0x014B6], bytes.fromhex("0020"))


class TestSramStub(unittest.TestCase):
    def test_build_dumper_stub_is_word_aligned(self) -> None:
        stub = build_dumper_stub()
        self.assertGreater(len(stub), 256)
        self.assertEqual(len(stub) % 4, 0)


if __name__ == "__main__":
    unittest.main()
