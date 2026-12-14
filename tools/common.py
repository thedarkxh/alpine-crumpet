"""Shared BootROM/DA1/SRAM-stub connection and NAND protocol helpers."""

import logging
import os
from pathlib import Path
import struct
import sys
import tempfile
import time

SRAM_STUB_ADDR = 0x00228000
CMD_GPDR = 0x52445047  # 'GPDR'
CMD_GPER = 0x52455047  # 'GPER'
CMD_GPWR = 0x52575047  # 'GPWR'
CMD_PEEK = 0x5045454B  # 'PEEK'
CMD_POKE = 0x504F4B45  # 'POKE'
SEED_TABLE_OFFSET = 0x21F74


def resolve_preloader(cli_path: str | None = None) -> str:
    """Resolve preloader_crumpet.bin from CLI, env, or common local locations."""
    candidates = [
        cli_path,
        os.environ.get("CRUMPET_PRELOADER"),
        str(Path.home() / "preloader_crumpet.bin"),
        str(Path.cwd() / "preloader_crumpet.bin"),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c).resolve())
    raise FileNotFoundError(
        "preloader_crumpet.bin not found. Pass --preloader or set CRUMPET_PRELOADER."
    )


def ensure_mtkclient(mtkclient_path: str | None = None) -> None:
    """Ensure mtkclient is importable, honoring --mtkclient or MTKCLIENT_PATH."""
    path = mtkclient_path or os.environ.get("MTKCLIENT_PATH")
    if path and path not in sys.path:
        sys.path.insert(0, path)
        return
    default_local = Path.home() / "Projects" / "mtkclient"
    if default_local.is_dir() and str(default_local) not in sys.path:
        sys.path.insert(0, str(default_local))


def load_seed_table(preloader_path: str) -> tuple[int, ...]:
    """Extract the 64-entry NAND randomizer seed table from preloader_crumpet.bin."""
    with open(preloader_path, "rb") as f:
        pl = f.read()
    if len(pl) < SEED_TABLE_OFFSET + 128:
        raise ValueError(f"Preloader too small ({len(pl)} bytes) for seed table")
    return struct.unpack("<64H", pl[SEED_TABLE_OFFSET : SEED_TABLE_OFFSET + 128])


def connect_brom_mtk(preloader_path: str, mtkclient_path: str | None = None):
    """Wait for MediaTek BROM (0e8d:0003), bypass security, and return Mtk handle."""
    ensure_mtkclient(mtkclient_path)
    from mtkclient.config.mtk_config import MtkConfig
    from mtkclient.Library.mtk_class import Mtk

    config = MtkConfig(loglevel=logging.INFO)
    config.preloader = preloader_path
    mtk = Mtk(config=config, loglevel=logging.INFO)

    print("Waiting for BROM device (0e8d:0003)...", flush=True)
    while not mtk.preloader.init():
        time.sleep(0.05)

    return mtk.bypass_security(), config


def connect_sram_stub(preloader_path: str, mtkclient_path: str | None = None):
    """Upload DA1 + EMI, jump to the SRAM NAND/memory server stub, and verify SYNC."""
    from .sram_nand_dumper import build_dumper_stub

    os.chdir(tempfile.gettempdir())
    stub = build_dumper_stub()
    mtk, config = connect_brom_mtk(preloader_path, mtkclient_path)

    mtk.daloader.daconfig.setup()
    mtk.daloader.daconfig.extract_emi(config.preloader)
    mtk.daloader.set_da()
    xflash = mtk.daloader.da

    if not xflash.upload_da1():
        raise RuntimeError("upload_da1 failed")
    xflash.get_expire_date()
    xflash.set_reset_key(0x68)
    xflash.set_checksum_level(0x0)
    xflash.get_connection_agent()
    xflash.send_emi(mtk.daloader.daconfig.emi)

    if not (xflash.xsend(xflash.cmd.BOOT_TO) and xflash.status() == 0):
        raise RuntimeError("BOOT_TO handshake failed")

    param = struct.pack("<QQ", SRAM_STUB_ADDR, len(stub))
    pkt1 = struct.pack("<III", xflash.cmd.MAGIC, xflash.data_type.DT_PROTOCOL_FLOW, len(param))
    if not (xflash.usbwrite(pkt1) and xflash.usbwrite(param) and xflash.send_data(stub)):
        raise RuntimeError("Failed to upload SRAM stub")

    time.sleep(0.2)
    sync = xflash.usbread(16, maxtimeout=10)
    if len(sync) != 16 or sync[12:16] != b"SYNC":
        raise RuntimeError(f"Bad SYNC response from SRAM stub: {sync.hex()}")
    return xflash


def gpdr_read_raw_page(xflash, page: int, dec_cfg: int = 0) -> bytes:
    """Read a full 4352-byte (4096 data + 256 OOB) NAND page via GPDR."""
    xflash.usbwrite(struct.pack("<3I", CMD_GPDR, page, dec_cfg))
    buf = bytearray()
    while len(buf) < 4352:
        buf.extend(xflash.usbread(min(4352 - len(buf), 64), maxtimeout=10))
    return bytes(buf)


def gpdr_read_data_page(xflash, page: int, dec_cfg: int = 0) -> bytes:
    """Read 4096-byte user data from a 4352-byte NAND page (4x 1024B sectors)."""
    raw = gpdr_read_raw_page(xflash, page, dec_cfg)
    return b"".join(raw[s * 1088 : s * 1088 + 1024] for s in range(4))


def gper_erase_block(xflash, page: int) -> None:
    """Erase the 64-page NAND block containing `page` via GPER."""
    xflash.usbwrite(struct.pack("<3I", CMD_GPER, page, 0))
    resp = xflash.usbread(4, maxtimeout=10)
    if resp != b"OKAY":
        raise RuntimeError(f"GPER failed at page {page:#x}: {resp!r}")


def gpwr_write_page(xflash, page: int, data_4096: bytes, enc_cfg: int) -> None:
    """Program a 4096-byte NAND page with hardware ECC/scrambler config via GPWR."""
    if len(data_4096) != 4096:
        raise ValueError(f"Expected 4096 bytes, got {len(data_4096)}")
    xflash.usbwrite(struct.pack("<3I", CMD_GPWR, page, enc_cfg))
    xflash.usbwrite(data_4096)
    resp = xflash.usbread(4, maxtimeout=10)
    if resp != b"OKAY":
        raise RuntimeError(f"GPWR failed at page {page:#x}: {resp!r}")


def peek_range(xflash, base: int, size: int) -> bytes:
    """Read `size` bytes from physical/SRAM address `base` in 16-byte PEEK chunks."""
    if size % 16 != 0:
        raise ValueError("size must be a multiple of 16 bytes")
    buf = bytearray()
    for off in range(0, size, 16):
        xflash.usbwrite(struct.pack("<3I", CMD_PEEK, base + off, 0))
        buf.extend(xflash.usbread(16, maxtimeout=5))
    return bytes(buf)
