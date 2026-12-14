# Alpine Crumpet

[![CI](https://github.com/thedarkxh/alpine-crumpet/actions/workflows/ci.yml/badge.svg)](https://github.com/thedarkxh/alpine-crumpet/actions/workflows/ci.yml)

Host-side BootROM/Preloader/LK tooling, custom ARM SRAM NAND/memory server, and Alpine ARMv7 initramfs payloads for bringing up standalone Linux on the **Amazon Echo Dot 3rd Gen (`C78MP8` / `crumpet`, MediaTek MT8516 / MT8167)**.

> **Hardware Safety Warning:** On `C78MP8` test-pad USB wiring, connect **only `D+`, `D-`, and `GND`**. Keep the **`5V VBUS` wire disconnected** whenever 12V barrel power is attached to avoid back-powering or damaging the host/target power rails.

---

## Hardware & Memory Map Summary

- **Target:** Amazon Echo Dot 3rd Gen (`C78MP8` / `crumpet`, model `AEOCP`)
- **SoC:** MediaTek MT8516 / MT8167 (`hwcode: 0x8167`, `hw_subcode: 0x8a00`, `SBC=True`, `DAA=True`)
- **NAND:** Micron 4Gb (512 MiB) SLC NAND (`4096` data + `256` OOB/ECC bytes per page, `64` pages/block)
- **DRAM:** 256 MiB (`0x40000000..0x4FFFFFFF`)
- **Boot Image Constraints (`boot_a`):**
  - Kernel load address: `0x40008000`
  - Ramdisk load address: `0x44000000`
  - **4.0 MiB Ramdisk Limit:** DTB reserves `0x44400000` (`ram_console`), `0x44410000` (`pstore`), and `0x444F0000` (`minirdump`), so compressed initramfs images must remain under **4 MiB**.

---

## Repository Structure

```text
alpine-crumpet/
├── tools/
│   ├── sram_nand_dumper.py  # Custom ARM SRAM stub (0x00228000): GPDR / GPER / GPWR / PEEK / POKE
│   ├── tethered_boot.py     # Unified Preloader -> LK runtime patcher & bisect probe runner
│   ├── build_boot_img.py    # Packs stock kernel + custom .cpio.gz ramdisk into boot_a image
│   ├── flash_boot_a.py      # Flashes & GPDR-verifies boot_a blocks via the SRAM stub
│   ├── diag_nand.py         # Reads reserve3, boot_a diag block, or DRAM ram_console/pstore
│   ├── common.py            # Shared BootROM / DA1 / SRAM-stub / NAND helpers
│   └── thumb_asm.py         # Thumb-2 MOVW / MOVT / BL instruction encoders
├── initramfs/
│   ├── init_open            # Open-AP Wi-Fi + USB gadget ACM/RNDIS + Dropbear + telemetry init
│   ├── init_wpa             # WPA2 Wi-Fi + UBIFS userdata + LED feedback init
│   ├── init_diag_probe      # Minimal NAND-logging diagnostic /init
│   ├── init_reboot_probe    # Minimal sysrq-b reboot probe /init
│   └── watchdog_keeper.c    # Userspace /dev/watchdog keepalive daemon
├── config/
│   └── wpa_supplicant.conf.example
├── docs/
│   └── BRINGUP_LOG.md       # Detailed reverse-engineering & diagnostic timeline
└── tests/
    └── test_tools.py        # Hardware-free unit tests for encoders, packing, and patch generation
```

---

## Quick Usage

Set environment variables (or pass `--preloader`, `--mtkclient`, `--boot-orig` flags):

```bash
export CRUMPET_PRELOADER=/path/to/preloader_crumpet.bin
export CRUMPET_BOOT_ORIG=/path/to/boot_a.bin
export MTKCLIENT_PATH=/path/to/mtkclient
```

### 1. Pack a custom ramdisk into `boot_a`

```bash
python3 -m tools.build_boot_img ramdisk_open.cpio.gz boot_a_custom.bin
```

### 2. Flash & verify `boot_a` over the SRAM NAND server

```bash
python3 -m tools.flash_boot_a boot_a_custom.bin
```

### 3. Tethered boot (`BootROM -> Patched Preloader -> Patched LK -> boot_a`)

```bash
python3 -m tools.tethered_boot --mode full
```

Available `--mode` profiles: `full`, `stock-a`, `cmdline-only`, `wdt-only`, `bypass-1d06`, `wdt-1598`, `probe-jump`, `probe-d8a4`, `probe-abort`.

### 4. Inspect NAND / DRAM diagnostics

```bash
python3 -m tools.diag_nand --target boot-diag
python3 -m tools.diag_nand --target ram-console
```

### 5. Run unit tests locally

```bash
python3 -m unittest discover -s tests -v
```

---

## Current Status

See [docs/BRINGUP_LOG.md](docs/BRINGUP_LOG.md) for the full diagnostic timeline, LK disassembly findings (`0x41E11D06` header SHA-256 bypass, `0x41E11598` `amzn_image_verify` bypass, `0x41E12D5C` WDT disable, 4-byte alignment constraint in Preloader), and the active kernel early-hang investigation after `blx r5` (`0x41E1D278`).

## License

[MIT](LICENSE)
