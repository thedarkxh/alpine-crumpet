import argparse
import os
import struct
import sys
import time

from .common import connect_sram_stub, resolve_preloader


class ArmAsm:
    def __init__(self, base=0x00228000):
        self.base = base
        self.code = []
        self.labels = {}
        self.fixups = []

    def pc_off(self):
        return len(self.code) * 4

    def label(self, name):
        self.labels[name] = self.pc_off()

    def emit(self, word):
        self.code.append(word & 0xFFFFFFFF)

    def ldr_lit(self, rd, val):
        idx = len(self.code)
        self.fixups.append(("lit", idx, rd, val))
        self.emit(0xE59F0000 | (rd << 12))

    def b(self, target, cond=0xE):
        idx = len(self.code)
        self.fixups.append(("b", idx, cond, target))
        self.emit((cond << 28) | 0x0A000000)

    def bl(self, target, cond=0xE):
        idx = len(self.code)
        self.fixups.append(("b", idx, cond, target, True))
        self.emit((cond << 28) | 0x0B000000)

    def finalize(self):
        pool_map = {}
        for f in self.fixups:
            if f[0] == "lit":
                _, idx, rd, val = f
                if val not in pool_map:
                    pool_map[val] = len(self.code) * 4
                    self.emit(val)
                target_off = pool_map[val]
                pc_val = idx * 4 + 8
                diff = target_off - pc_val
                assert 0 <= diff < 4096, f"Literal offset out of range: {diff}"
                self.code[idx] = 0xE59F0000 | (rd << 12) | diff
            elif f[0] == "b":
                is_link = len(f) == 5
                idx, cond, target = f[1], f[2], f[3]
                target_off = self.labels[target]
                pc_val = idx * 4 + 8
                imm24 = ((target_off - pc_val) >> 2) & 0xFFFFFF
                op = 0x0B000000 if is_link else 0x0A000000
                self.code[idx] = (cond << 28) | op | imm24
        return struct.pack(f"<{len(self.code)}I", *self.code)


def build_dumper_stub():
    a = ArmAsm(0x00228000)

    a.ldr_lit(13, 0x00237FF0)  # sp = 0x00237FF0
    a.ldr_lit(4, 0x11100000)   # r4 = MUSB_BASE

    # Send 16-byte SYNC packet (0xFEEEEEEF, 1, 4, "SYNC")
    a.ldr_lit(0, 0x00228F00)
    a.ldr_lit(1, 0xFEEEEEEF)
    a.emit(0xE5801000)
    a.emit(0xE3A01001)
    a.emit(0xE5801004)
    a.emit(0xE3A01004)
    a.emit(0xE5801008)
    a.ldr_lit(1, 0x434E5953)
    a.emit(0xE580100C)
    a.emit(0xE3A01010)
    a.bl("usb_send")

    # Command loop: reads 12-byte packet (cmd=r8, arg0=r9, arg1=r10)
    a.label("cmd_loop")
    a.emit(0xE3A01001)         # mov r1, #1
    a.emit(0xE5C4100E)         # strb r1, [r4, #0x0e] (INDEX = 1)
    a.label("wait_rx")
    a.emit(0xE1D401B6)         # ldrh r0, [r4, #0x16] (RXCSR)
    a.emit(0xE3100001)         # tst r0, #1
    a.b("wait_rx", cond=0x0)
    a.emit(0xE5948024)         # ldr r8, [r4, #0x24]  (cmd)
    a.emit(0xE5949024)         # ldr r9, [r4, #0x24]  (arg0)
    a.emit(0xE594A024)         # ldr r10, [r4, #0x24] (arg1)
    a.emit(0xE3C00001)         # bic r0, r0, #1
    a.emit(0xE1C401B6)         # strh r0, [r4, #0x16]

    a.ldr_lit(0, 0x52445047)   # "GPDR"
    a.emit(0xE1580000)
    a.b("do_read_page", cond=0x0)

    a.ldr_lit(0, 0x5045454B)   # "PEEK"
    a.emit(0xE1580000)
    a.b("do_peek", cond=0x0)

    a.ldr_lit(0, 0x504F4B45)   # "POKE"
    a.emit(0xE1580000)
    a.b("do_poke", cond=0x0)

    a.ldr_lit(0, 0x52455047)   # "GPER" (erase block: arg0=page_idx)
    a.emit(0xE1580000)
    a.b("do_erase_block", cond=0x0)

    a.ldr_lit(0, 0x52575047)   # "GPWR" (write page: arg0=page_idx, arg1=random_cnfg)
    a.emit(0xE1580000)
    a.b("do_write_page", cond=0x0)

    a.b("cmd_loop")

    # do_peek: r9 = addr -> send 16 bytes
    a.label("do_peek")
    a.emit(0xE1A00009)
    a.emit(0xE3A01010)
    a.bl("usb_send")
    a.b("cmd_loop")

    # do_poke: [r9] = r10 -> send 4-byte "OKAY"
    a.label("do_poke")
    a.emit(0xE589A000)         # str r10, [r9]
    a.ldr_lit(0, 0x00228F00)
    a.ldr_lit(1, 0x59414B4F)   # "OKAY"
    a.emit(0xE5801000)
    a.emit(0xE3A01004)
    a.bl("usb_send")
    a.b("cmd_loop")

    # do_read_page: r9 = page_idx, r10 = nfi_random_cnfg -> read 4352 bytes into 0x00229000
    a.label("do_read_page")
    a.ldr_lit(5, 0x11001000)
    a.ldr_lit(0, 0x00048801)
    a.emit(0xE5850004)         # NFI_PAGEFMT = 0x00048801 (4K, 1024B sec, 64B spare, 8B FDM)
    a.emit(0xE3A00003)
    a.emit(0xE5850008)         # NFI_CON = 3
    a.emit(0xE3A00000)
    a.emit(0xE5850008)         # NFI_CON = 0
    a.emit(0xE585A238)         # str r10, [r5, #0x238] (NFI_RANDOM_CNFG = r10)
    a.emit(0xE3A00A06)
    a.emit(0xE1C500B0)         # NFI_CNFG = 0x6000
    a.emit(0xE3A00000)
    a.emit(0xE5850020)         # NFI_CMD = 0x00
    a.label("wait_cmd1")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("wait_cmd1", cond=0x1)

    a.emit(0xE3A00000)
    a.emit(0xE5850034)         # COLADDR = 0
    a.emit(0xE5859038)         # ROWADDR = page_idx
    a.emit(0xE3A00032)
    a.emit(0xE5850030)         # ADDRNOB = 0x32
    a.label("wait_addr1")
    a.emit(0xE5950060)
    a.emit(0xE3100002)
    a.b("wait_addr1", cond=0x1)

    a.emit(0xE3A00030)
    a.emit(0xE5850020)         # NFI_CMD = 0x30
    a.label("wait_cmd2")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("wait_cmd2", cond=0x1)

    a.emit(0xE3A00A0A)         # 0xA000 delay
    a.label("wait_tr")
    a.emit(0xE2500001)
    a.b("wait_tr", cond=0x1)

    a.ldr_lit(0, 0x00006002)
    a.emit(0xE35A0000)         # cmp r10, #0
    a.emit(0x13800030)         # orrne r0, r0, #0x30 -> 0x6032 if randomizer enabled
    a.emit(0xE1C500B0)         # NFI_CNFG = 0x6002 or 0x6032
    a.ldr_lit(0, 0x00004100)
    a.emit(0xE5850008)         # NFI_CON = 0x00004100 (4 sectors << 12 | 0x100 BRD)
    a.emit(0xE3A00001)
    a.emit(0xE1C504B0)         # NFI_STRDATA = 1

    a.ldr_lit(6, 0x00229000)
    a.ldr_lit(7, 4352)
    a.label("pio_loop")
    a.emit(0xE3A01904)         # mov r1, #0x10000 (timeout per word)
    a.label("pio_wait")
    a.emit(0xE5950058)         # ldr r0, [r5, #0x58] (NFI_PIO_DIRDY)
    a.emit(0xE3100001)         # tst r0, #1
    a.b("pio_ready", cond=0x1) # bne pio_ready
    a.emit(0xE2511001)         # subs r1, r1, #1
    a.b("pio_wait", cond=0x1)  # bne pio_wait
    a.b("pio_done")            # timeout -> break out cleanly
    a.label("pio_ready")
    a.emit(0xE5950054)         # ldr r0, [r5, #0x54] (NFI_DATAR 32-bit)
    a.emit(0xE4860004)         # str r0, [r6], #4
    a.emit(0xE2577004)         # subs r7, r7, #4
    a.b("pio_loop", cond=0x1)  # bne pio_loop
    a.label("pio_done")

    a.ldr_lit(0, 0x00229000)
    a.ldr_lit(1, 4352)
    a.bl("usb_send")
    a.b("cmd_loop")

    # do_erase_block: r9 = page_idx -> erase block, wait ready, send 4-byte "OKAY"
    a.label("do_erase_block")
    a.ldr_lit(5, 0x11001000)
    a.emit(0xE3A00003)
    a.emit(0xE5850008)         # NFI_CON = 3
    a.emit(0xE3A00000)
    a.emit(0xE5850008)         # NFI_CON = 0
    a.emit(0xE3A00A04)         # mov r0, #0x4000 (OP_ERASE)
    a.emit(0xE1C500B0)         # NFI_CNFG = 0x4000
    a.emit(0xE3A00060)
    a.emit(0xE5850020)         # NFI_CMD = 0x60
    a.label("er_wcmd1")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("er_wcmd1", cond=0x1)
    a.emit(0xE3A00000)
    a.emit(0xE5850034)         # COLADDR = 0
    a.emit(0xE5859038)         # ROWADDR = page_idx
    a.emit(0xE3A00030)
    a.emit(0xE5850030)         # ADDRNOB = 0x30
    a.label("er_waddr")
    a.emit(0xE5950060)
    a.emit(0xE3100002)
    a.b("er_waddr", cond=0x1)
    a.emit(0xE3A000D0)
    a.emit(0xE5850020)         # NFI_CMD = 0xD0
    a.label("er_wcmd2")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("er_wcmd2", cond=0x1)
    a.label("er_wbusy")
    a.emit(0xE5950060)
    a.emit(0xE3100C01)         # tst r0, #0x100 (BUSY)
    a.b("er_wbusy", cond=0x1)
    a.ldr_lit(0, 0x00228F00)
    a.ldr_lit(1, 0x59414B4F)   # "OKAY"
    a.emit(0xE5801000)
    a.emit(0xE3A01004)
    a.bl("usb_send")
    a.b("cmd_loop")

    # do_write_page: r9 = page_idx, r10 = nfi_random_cnfg_enc -> recv 4096B, program with HW BCH+randomizer
    a.label("do_write_page")
    a.ldr_lit(0, 0x00229000)
    a.ldr_lit(1, 4096)
    a.bl("usb_recv")

    a.ldr_lit(5, 0x11001000)
    a.ldr_lit(0, 0x00048801)
    a.emit(0xE5850004)         # NFI_PAGEFMT = 0x00048801
    a.emit(0xE3A00003)
    a.emit(0xE5850008)         # NFI_CON = 3
    a.emit(0xE3A00000)
    a.emit(0xE5850008)         # NFI_CON = 0

    # Configure ECC encoder at 0x11002000
    a.ldr_lit(6, 0x11002000)
    a.emit(0xE3A00000)
    a.emit(0xE5860000)         # ECC_ENCCON = 0
    a.ldr_lit(0, 0x2040002C)
    a.emit(0xE5860004)         # ECC_ENCCNFG = 0x2040002c (1032B, BCH-32)
    a.emit(0xE3A00001)
    a.emit(0xE5860000)         # ECC_ENCCON = 1

    # Set FDM 0..3 (0x110010a0..0x110010bc) = 0xFFFFFFFF
    a.emit(0xE3E00000)         # mvn r0, #0 (0xFFFFFFFF)
    a.emit(0xE28510A0)         # add r1, r5, #0xa0
    a.emit(0xE3A02008)         # mov r2, #8
    a.label("fdm_loop")
    a.emit(0xE4810004)         # str r0, [r1], #4
    a.emit(0xE2522001)
    a.b("fdm_loop", cond=0x1)

    a.emit(0xE585A238)         # NFI_RANDOM_CNFG = r10
    a.emit(0xE3A00A03)         # mov r0, #0x3000 (OP_PRGM, READ_MODE=0)
    a.emit(0xE1C500B0)         # NFI_CNFG = 0x3000
    a.emit(0xE3A00080)
    a.emit(0xE5850020)         # NFI_CMD = 0x80
    a.label("wr_wcmd1")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("wr_wcmd1", cond=0x1)

    a.emit(0xE3A00000)
    a.emit(0xE5850034)         # COLADDR = 0
    a.emit(0xE5859038)         # ROWADDR = page_idx
    a.emit(0xE3A00032)
    a.emit(0xE5850030)         # ADDRNOB = 0x32
    a.label("wr_waddr")
    a.emit(0xE5950060)
    a.emit(0xE3100002)
    a.b("wr_waddr", cond=0x1)

    a.ldr_lit(0, 0x00003300)   # OP_PRGM | AUTO_FMT_EN | HW_ECC_EN
    a.emit(0xE35A0000)
    a.emit(0x13800030)         # orrne r0, r0, #0x30 -> 0x3330
    a.emit(0xE1C500B0)         # NFI_CNFG = 0x3300 or 0x3330
    a.ldr_lit(0, 0x00004200)   # 4 sectors << 12 | BWR 0x200
    a.emit(0xE5850008)
    a.emit(0xE3A00001)
    a.emit(0xE1C504B0)         # NFI_STRDATA = 1

    a.ldr_lit(6, 0x00229000)
    a.ldr_lit(7, 4096)
    a.label("wr_pio_loop")
    a.emit(0xE3A01904)
    a.label("wr_pio_wait")
    a.emit(0xE5950058)
    a.emit(0xE3100001)
    a.b("wr_pio_wait", cond=0x0)
    a.emit(0xE4960004)         # ldr r0, [r6], #4
    a.emit(0xE5850050)         # str r0, [r5, #0x50] (NFI_DATAW)
    a.emit(0xE2577004)         # subs r7, r7, #4
    a.b("wr_pio_loop", cond=0x1)

    # Wait for NFI_ADDRCNTR[16:12] >= 4
    a.label("wr_wcnt")
    a.emit(0xE5950070)         # ldr r0, [r5, #0x70]
    a.emit(0xE1A00620)         # lsr r0, r0, #12
    a.emit(0xE200001F)         # and r0, r0, #0x1f
    a.emit(0xE3500004)         # cmp r0, #4
    a.b("wr_wcnt", cond=0x3)   # blo wr_wcnt

    a.emit(0xE3A00000)
    a.emit(0xE5850008)         # NFI_CON = 0
    a.ldr_lit(6, 0x11002000)
    a.emit(0xE5860000)         # ECC_ENCCON = 0
    a.emit(0xE3A00010)
    a.emit(0xE5850020)         # NFI_CMD = 0x10 (Program Confirm)
    a.label("wr_wcmd2")
    a.emit(0xE5950060)
    a.emit(0xE3100001)
    a.b("wr_wcmd2", cond=0x1)
    a.label("wr_wbusy")
    a.emit(0xE5950060)
    a.emit(0xE3100C01)         # tst r0, #0x100 (BUSY)
    a.b("wr_wbusy", cond=0x1)

    a.ldr_lit(0, 0x00228F00)
    a.ldr_lit(1, 0x59414B4F)   # "OKAY"
    a.emit(0xE5801000)
    a.emit(0xE3A01004)
    a.bl("usb_send")
    a.b("cmd_loop")

    # usb_recv(r0 = buf, r1 = len)
    a.label("usb_recv")
    a.emit(0xE92D4070)         # push {r4, r5, r6, lr}
    a.ldr_lit(4, 0x11100000)
    a.emit(0xE3A02001)
    a.emit(0xE5C4200E)         # INDEX = 1
    a.label("rx_loop")
    a.emit(0xE3510000)
    a.b("rx_done", cond=0x0)
    a.label("rx_wait")
    a.emit(0xE1D421B6)         # ldrh r2, [r4, #0x16] (RXCSR)
    a.emit(0xE3120001)
    a.b("rx_wait", cond=0x0)
    a.emit(0xE1D431B8)         # ldrh r3, [r4, #0x18] (RXCOUNT)
    a.emit(0xE0411003)         # sub r1, r1, r3
    a.label("rx_fifo")
    a.emit(0xE3530004)
    a.b("rx_byte", cond=0xB)
    a.emit(0xE5945024)         # ldr r5, [r4, #0x24]
    a.emit(0xE4805004)         # str r5, [r0], #4
    a.emit(0xE2433004)
    a.b("rx_fifo")
    a.label("rx_byte")
    a.emit(0xE3530000)
    a.b("rx_ack", cond=0x0)
    a.emit(0xE5D45024)
    a.emit(0xE4C05001)
    a.emit(0xE2433001)
    a.b("rx_byte")
    a.label("rx_ack")
    a.emit(0xE3C22001)         # bic r2, r2, #1
    a.emit(0xE1C421B6)         # strh r2, [r4, #0x16]
    a.b("rx_loop")
    a.label("rx_done")
    a.emit(0xE8BD8070)         # pop {r4, r5, r6, pc}

    # usb_send(r0 = buf, r1 = len)
    a.label("usb_send")
    a.emit(0xE92D4070)
    a.ldr_lit(4, 0x11100000)
    a.emit(0xE3A02001)
    a.emit(0xE5C4200E)
    a.label("usb_tx_loop")
    a.emit(0xE3510000)
    a.b("usb_tx_done", cond=0x0)
    a.emit(0xE1A02001)
    a.emit(0xE3520040)
    a.emit(0xC3A02040)
    a.emit(0xE0411002)
    a.emit(0xE1A03002)
    a.label("fifo_wr")
    a.emit(0xE3530004)
    a.b("fifo_wr_byte", cond=0xB)
    a.emit(0xE4905004)
    a.emit(0xE5845024)
    a.emit(0xE2433004)
    a.b("fifo_wr")
    a.label("fifo_wr_byte")
    a.emit(0xE3530000)
    a.b("fifo_kick", cond=0x0)
    a.emit(0xE4D05001)
    a.emit(0xE5C45024)
    a.emit(0xE2433001)
    a.b("fifo_wr_byte")
    a.label("fifo_kick")
    a.emit(0xE1D451B2)
    a.emit(0xE3855001)
    a.emit(0xE1C451B2)
    a.label("wait_tx_rdy")
    a.emit(0xE1D451B2)
    a.emit(0xE3150001)
    a.b("wait_tx_rdy", cond=0x1)
    a.b("usb_tx_loop")
    a.label("usb_tx_done")
    a.emit(0xE8BD8070)

    return a.finalize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SRAM NAND/Memory server stub for C78MP8")
    parser.add_argument("--disasm", action="store_true", help="Disassemble the ARM stub and exit")
    parser.add_argument("--preloader", help="Path to preloader_crumpet.bin")
    parser.add_argument("--mtkclient", help="Path to mtkclient checkout")
    args = parser.parse_args()

    stub = build_dumper_stub()

    if args.disasm:
        import capstone

        md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
        for i in md.disasm(stub, 0x00228000):
            print(f"0x{i.address:x}: {i.mnemonic:10s} {i.op_str}")
        print(f"Total stub size: {len(stub)} bytes")
        sys.exit(0)

    preloader = resolve_preloader(args.preloader)
    xflash = connect_sram_stub(preloader, args.mtkclient)
    print(f"SRAM NAND server ({len(stub)} bytes, GPDR/GPER/GPWR/PEEK/POKE) is LIVE at 0x00228000!")

    for p in [0, 16384]:
        xflash.usbwrite(struct.pack("<3I", 0x52445047, p, 0xAED50000))
        buf = bytearray()
        while len(buf) < 4352:
            buf.extend(xflash.usbread(min(4352 - len(buf), 64), maxtimeout=10))
        print(f"Page {p} (0xAED50000)[:64]: {bytes(buf[:64]).hex()}")
        print(f"Page {p} ascii[:32]: {bytes(buf[:32])}")
