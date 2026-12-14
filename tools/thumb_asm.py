"""Minimal Thumb-2 instruction encoders for Preloader/LK runtime patching."""

import struct


def enc_movw(rd: int, imm16: int) -> bytes:
    """Encode a Thumb-2 MOVW Rd, #imm16 instruction."""
    if not (0 <= rd <= 15) or not (0 <= imm16 <= 0xFFFF):
        raise ValueError(f"Invalid MOVW operands: rd={rd}, imm16={imm16:#x}")
    return struct.pack(
        "<HH",
        0xF240 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF),
        (((imm16 >> 8) & 0x7) << 12) | (rd << 8) | (imm16 & 0xFF),
    )


def enc_movt(rd: int, imm16: int) -> bytes:
    """Encode a Thumb-2 MOVT Rd, #imm16 instruction."""
    if not (0 <= rd <= 15) or not (0 <= imm16 <= 0xFFFF):
        raise ValueError(f"Invalid MOVT operands: rd={rd}, imm16={imm16:#x}")
    return struct.pack(
        "<HH",
        0xF2C0 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF),
        (((imm16 >> 8) & 0x7) << 12) | (rd << 8) | (imm16 & 0xFF),
    )


def enc_bl(src: int, dst: int) -> bytes:
    """Encode a Thumb-2 BL target instruction from src to dst."""
    off = dst - (src + 4)
    if not (-0x1000000 <= off <= 0xFFFFFF):
        raise ValueError(f"BL target out of range: {src:#x} -> {dst:#x}")
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | ((off >> 12) & 0x3FF),
        0xD000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7FF),
    )
