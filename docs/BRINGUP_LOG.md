# Echo Dot 3rd Gen (`C78MP8` / Crumpet) Standalone LinuxBring-Up Log

**Last updated:** 2026-12-14  
**Goal:** Run standalone Linux (Alpine ARMv7 + stock `4.4.22+` kernel & drivers from `boot_a`) on the Amazon Echo Dot 3rd Gen (`C78MP8` / `crumpet`) with Wi-Fi, Dropbear SSH, network dashboard, wake word `"Maha"`, and live microphone streaming to a Void Linux host.

> **Security & Privacy Note:** All passwords, Wi-Fi PSKs, API keys, and personal identifiers are omitted from this document.

---

## 1. Hardware & Host Environment

- **Target Device:** Amazon Echo Dot 3rd Gen (`C78MP8`, codename `crumpet`, model `AEOCP`)
  - **SoC:** MediaTek MT8516 / MT8167 (`hwcode: 0x8167`, `hw_subcode: 0x8a00`, `hw_ver: 0xcb00`, `sw_ver: 0x1`)
  - **Security Config (`0xe5`):** `SBC=True`, `SLA=False`, `DAA=True`, `SWJTAG=True`, `Mem read/write auth=True`, `Cmd 0xC8 blocked=True`
  - **NAND:** Micron `2c dc 80 a6` 4Gb (512 MiB) SLC NAND, 4352-byte physical pages (`4096` data + `256` OOB/ECC; `4 x 1088` sectors), `64` pages/block
  - **DRAM:** 256 MiB (`0x40000000..0x4fffffff`)
  - **USB Wiring:** `D+`, `D-`, and `GND` connected to test pads; `5V VBUS` wire intentionally **disconnected** (never connect 5V VBUS to test pads while 12V barrel power is attached).
- **Host Environment:** Void Linux x86_64
  - `mtkclient` (`$MTKCLIENT_PATH`)
  - `qemu-arm-static`: `/usr/bin/qemu-arm-static`
  - `adb`: `/usr/bin/adb`
  - Host Wi-Fi AP interface: `wlp2s0` (`crumpet_setup`, open 2.4 GHz AP on channel 6, static IP `10.42.0.1/24`)

---

## 2. Partition Layout & Stock Dumps (`dumps/`)

Parsed from `brhgptpl_0.bin` (`0x4000`, 18 partitions):
- `11: reserve3` — pages `0x000c40..0x000dff` (confirmed 100% empty `0xFF`)
- `13: boot_a` — pages `0x001300..0x00223f` (`0x0F40` pages = `15,990,784` bytes max)
- `17: userdata` — pages `0x003e80..0x01fdff` (`142M` total, `41M` free on `boot_b` `df -h`)

### Dumped Files (`dumps/`)
- `boot_a.bin` (`15,990,784` bytes) / `boot_a_4320.bin` (`16,865,280` bytes)
- `brhgptpl_0.bin` (`262,144` bytes) / `brhgptpl_0_4320.bin` (`276,480` bytes)
- `idme_nand.bin` (`2,097,152` bytes) / `idme_nand_4320.bin` (`2,211,840` bytes)
- `lk_a.bin` (`1,572,864` bytes; loaded at `0x41E00000` after `0x200`-byte header) / `lk_a_4320.bin` (`1,658,880` bytes)
- `ramdisk_a.cpio` (`5,969,152` bytes, extracted to `rd_extract/` and `rd_check/`)
- Preloader: `preloader_crumpet.bin` (`150,148` bytes)

### `boot_a.bin` Header & Memory Map
```text
ksz=0x5e6137 (6,185,271 B)   kaddr=0x40008000
rsz=0x38bede (3,718,878 B)   raddr=0x44000000
tags=0x4e000000              pgsz=2048 (0x800)
```
- `boot_a.bin` header `cmdline` (`0x40..0x240`):
  `bootopt=64S3,32N2,32N2 lowmemorykiller.minfree=1536,2048,4096,8192,16384,16384 lowmemorykiller.adj=0,100,200,300,900,906 buildvariant=user veritykeyid=id:f3530e18f64d11fc25eb2dd762979f078de990bf`
- `boot_a.bin` DTB (`0x53e3e0..0x5e7137`) reserves `0x44400000` (`ram_console`), `0x44410000` (`pstore`), `0x444f0000` (`minirdump`) — leaving **4.0 MiB** (`0x44000000..0x44400000`) for the ramdisk.
- `boot_a.bin` trailing X.509 certificate starts at `0x973000`.
- DTB compatible/driver strings observed: `mediatek,mt8167-usb20`, `mediatek,mt8167-usb11`, `mediatek,mt76x8_wifi_sdio`, `issi,is31fl3236`, `nand`, `nand-ecc-mode`, `nand-on-flash-bbt`. (`mt_usb` / `musb` strings are not in the DTB.)

---

## 3. Normal Mode (`boot_b`) Observations via `adb`

- `boot_b` (`0e8d:201c`, `G0911M0793222CEU`) enumerates ADB **without** 5V VBUS connected.
- `adb shell` runs as `uid=2000(shell)` with SELinux enforcing (`[ro.boot.selinux]: [enforce]`, `[ro.boot.slot_suffix]: [_b]`).
- **Blocked for `shell`:** `/dev/snd/`, `/proc/asound/cards`, `/dev/socket/`, `/sys/class/leds/*`, `/proc/mtd`, `/init*.rc`, `/sys/class/android_usb/android0/*`, `/sys/devices/platform/mt_usb/cmode` (`Permission denied`); `tinypcminfo` fails on `/dev/snd/pcmC0D0c`; `service list` has no audio service.
- **Readable props & paths on `boot_b`:**
  - `[sys.usb.configfs]: [0]`, `[sys.usb.ffs.ready]: [1]`, `[sys.usb.config]: [adb]`, `[sys.usb.vid]: [0E8D]`
  - `df -h`: `/dev/storage/by-name/userdata` (`142M` total, `93M` used, `41M` avail, `/data`), `/dev/storage/by-name/cache` (`3.6M`, `/cache`)
  - Wi-Fi modules in `/system/lib/modules/`: `wlan_mt76x8_sdio_prealloc.ko` (`6,752` B), `wlan_mt76x8_sdio.ko` (`1,559,360` B, `vermagic: 4.4.22+ SMP preempt mod_unload ARMv7 p2v8`), `btmtksdio.ko`, `perfinfo.ko`, `perf_cpu_info.ko` (no `wmt*` or `stp*` binaries in `/system/bin/`).
  - Wi-Fi firmware in `/vendor/firmware/`: `EEPROM_MT7668.bin`, `TxPwrLimit_MT76x8.dat`, `WIFI_RAM_CODE2_SDIO_MT7668.bin`, `WIFI_RAM_CODE_MT7668.bin`, `mt7668_patch_e2_hdr.bin`, `wifi.cfg`.

---

## 4. Core Scripts & Artifacts

### Core Tooling Scripts (`tools/`)
1. `sram_nand_dumper.py` — Uploads DA1 + EMI + SRAM stub (`0x00228000`) via Kamakiri (`mt8167_payload.bin`) with VBUS override; supports `SYNC`, `GPDR` (`0x52445047`), `PEEK` (`0x5045454B`, 16B), `POKE` (`0x504F4B45`), and `GPER`.
2. `build_boot_img.py` — Packs `boot_a.bin` header + kernel (`6,185,271` B) + custom `<ramdisk.cpio.gz>` (updates `ramdisk_size` at offset `16`, keeps `kaddr=0x40008000`, `raddr=0x44000000`, `pgsz=2048`).
3. `flash_boot_a.py` — Flashes `boot_a_custom.bin` (or stock `boot_a.bin`) per 64-page block to `boot_a` (start page `0x1300`) with `GPDR` read-back verification and `GPER 0x2100`.
4. `tethered_boot.py` — Patches `preloader_crumpet.bin` in memory and jumps to `0x00201000`:
   - `0x014B4`: `movs r0, #0` (force Preloader `active_slot=0` -> `lk_a`)
   - `0x0EBEC` (`0x0020F8EC`): `bl #0x0021C670` (cave at `0x1B970`)
   - Cave patches on `lk_a` (`0x41E00000`):
     - `0x41E0EE20`: `movs r0, #0` (`strh`, force `lk_a` `active_slot=0` -> `boot_a`)
     - `0x41E12D5C`: `b.w #0x41E12D1C` (`mtk_wdt_init` -> `mtk_wdt_disable`)
     - `0x41E11D06`: `b #0x41E11D16` (`0xE006` `strh`, bypass `sha256(boot_hdr)` `memcmp`)
     - `0x41E11598`: `movs r0, #0; b #0x41E1159E` (`0xE0002000` `str`, return `0` with `g_boot_state=0` green on unsigned images)
     - `0x41E34599`: replace `skip_initramfs ubi.block=1,%d ...` with `selinux=0 panic=5 initcall_blacklist=mtk_wdt_init,mtk_wdt_driver_init\x00`
     - `dccimvac` on all patched addresses + `ICIALLU` (`mcr p15, 0, r0, c7, c5, 0`) + `dsb` + `isb`

### Local Workspace Artifacts (`alpine_crumpet/`, excluded from Git)
- `alpine-minirootfs.tar.gz` (`2.9M`), `rootfs/` (full Alpine ARMv7 + `dropbear`, `wpa_supplicant`, `iw`, `mtd-utils-ubi`, modules, firmware), `rootfs_slim/`, `rootfs_open/` (`iw` 6.9, `dropbear` v2024.86, `busybox` with `nandwrite`/`nanddump`, modules, firmware)
- `ramdisk_open.cpio.gz` (`3.1M`), `ramdisk_rd_test.cpio.gz` (`3.6M`), `ramdisk_min_diag.cpio.gz` (`868K`), `ramdisk_stockrd.cpio.gz` (`2.7M`), `ramdisk_min.cpio.gz` (`871K`), `ramdisk_slim.cpio.gz` (`5.6M`), `ramdisk_alpine.cpio.gz` (`7.5M`), `ramdisk_custom.cpio.gz` (`9.4M`)
- `boot_a_custom.bin` (`6.8M` currently flashed with `/tmp/ramdisk_min_reboot.cpio.gz`), `boot_a_stockrd.bin` (`8.6M`), `boot_a_test.bin` (`6.8M`)
- `init_open` (`4.0K`): mounts `proc`/`sys`/`dev`, toggles `/sys/class/leds/*/brightness`, sets `musb_skip_charge_detect=1`, `android0` `0E8D:200A` `acm`, `cmode=1`, symlinks `/vendor/firmware` and `/etc/firmware` -> `/lib/firmware`, loads `wlan_mt76x8_sdio*.ko`, connects `wlan0` to `crumpet_setup`, sends telemetry to `192.168.7.1:9999` and `10.42.0.1:9999`, dumps telemetry via `nandwrite` to `reserve3` / `boot_a` `0xE00000`, starts `nc` shell (`:23`) and `dropbear` (`:22`).
- `read_reserve3.py`, `dump_ram_console.py`, `check_reserve3.py`, `make_wdt_keeper.py`, `watchdog_keeper.c` / `watchdog_keeper`, `Offline Echo Dot Usage - Google Gemini.pdf`

---

## 5. Hurdles Solved & Diagnostic Timeline

1. **~70s Watchdog Reboot (`wdt_by_pass_pwk`):**
   - Solved by patching `lk_a` `mtk_wdt_init` (`0x41E12D5C` -> `b.w #0x41E12D1C`) and blacklisting `mtk_wdt_init,mtk_wdt_driver_init`.
2. **4 MiB Ramdisk Limit at `0x44000000`:**
   - Larger ramdisks overlapped `ram_console` (`0x44400000`). Keeping compressed ramdisks `< 4 MiB` (`3.1M`, `888K`) avoids this.
3. **`lk_a` Header SHA-256 Check (`0x41E11D06`):**
   - WDT split test (`cmdline_str = "selinux=0 panic=5"`) stayed solid cyan >100s, proving `lk_a` halted before Linux.
   - Disassembly of `lk_a.bin` (`0x41E11CEC..0x41E11D14`) revealed `sha256(boot_hdr, 0x260)` + `memcmp` returning `-13` (`mvn r0, #0xc`) before `amzn_target_is_unlocked` was checked, sending `0x41E1D6CA` into `0x41E1E3B4` (halt/fastboot).
   - Fixed by patching `0x41E11D06` (`cbz` -> `b #0x41E11D16`).
4. **4-Byte Alignment Fault in Preloader (`SCTLR.A = 1`):**
   - Probing `0x41E1D27A` (`% 4 == 2`) with a 32-bit `str r3, [r2]` caused an immediate alignment Data Abort (no cyan light).
   - Moving the probe to 4-byte aligned `0x41E1D278` (`ldr r5, [sp, #0x18]; blx r5` -> `b.w #0x41E12DE0` `mtk_wdt_sw_reset`) blinked cyan and warm-rebooted to `boot_b`, **proving `lk_a` reaches `blx r5`**.
5. **`amzn_target_is_unlocked` (`0x41E018D4`) & `amzn_image_verify` (`0x41E11548`) Isolation:**
   - Stock `boot_a.bin` with `tethered_boot_stock_a.py` (only `active_slot=0`), `tethered_boot_cmdline_only.py` (`+ 0x41E34599`), `tethered_boot_wdt_only.py` (`+ 0x41E12D5C`), and `tethered_boot_1d06_only.py` (`+ 0x41E11D06`) **all booted to green LED**.
   - Patching `0x41E018D4 -> 1`, `0x41E11D84`, `0x41E1157C`, `0x41E11588`, or `0x41E1158C` caused `lk_a` to stay cyan full (either setting `g_boot_state=2` or skipping cert struct setup / `0x41E115AE..0x41E11694`).
   - Clean replacement: patch `0x41E11598` (`movs r0, #0; b #0x41E1159E`), verified on instruction boundaries (`0x41E11598` 2B + `0x41E1159A` 4B -> `0x41E1159E` 2B), and verified with `0x41E1D278` probe (`rebooted to normal`).

---

## 6. Current State & Open Gap

- **Currently flashed on `boot_a`:** `boot_a_custom.bin` (`7,077,888` B, `27` blocks) containing `/tmp/ramdisk_min_reboot.cpio.gz` (`888,464` B, `/init` calls `sysrq-b` and `reboot -f`).
- **Observed result (`task-5381` / `task-5385`):** With `/tmp/tethered_boot_wdt_1598.py` (no `initcall_blacklist`, `0x41E11D06` + `0x41E11598`), the device did **not** reboot (`No 0e8d/18d1/1949`, `adb devices -l` empty at 64s).
- **Remaining question:** `lk_a` reaches `blx r5` (`0x41E1D278`) on `boot_a_custom.bin`, yet even an `888 KB` minimal reboot-only ramdisk did not reboot — indicating either `boot_a` kernel hangs very early after `blx r5` when booting `boot_a_custom.bin` (before `mtk_wdt_driver_init` / `populate_rootfs`), or `tethered_boot` needs to be tested with `0x41E11598` on stock `boot_a.bin` / `ramdisk_a` to confirm why `boot_a_custom.bin` differs from stock `boot_a.bin`.

---

## 7. Historical Lab Inventory & Consolidated Mapping

### A. `scratch_scripts/` (Copied from Conversation Scratch)
- `sram_nand_dumper.py` (`16K`): Core BootROM -> Kamakiri -> DA1 -> SRAM stub (`0x00228000`) NAND/memory server (`SYNC`, `GPDR`, `PEEK`, `POKE`, `GPER`).
- `tethered_boot.py` (`4.7K`): Main tethered boot script patching Preloader (`0x014B4`, `0x0EBEC` -> cave `0x1B970`) and `lk_a` (`0x41E0EE20`, `0x41E12D5C`, `0x41E11D06`, `0x41E11598`, `0x41E34599`, `ICIALLU`).
- `build_boot_img.py` (`1.5K`): Packs `boot_a.bin` header + kernel + custom `.cpio.gz` ramdisk with updated `ramdisk_size`.
- `flash_boot_a.py` (`5.1K`): Flashes `boot_a` per 64-page block with `GPDR` read-back verify + `GPER 0x2100`.
- `nand_read_id.py` (`4.7K`) & `test_custom_code.py` (`2.8K`): Early SRAM/NAND bring-up tests.
- `raw4.bin`, `raw8.bin`, `dec4.bin`, `dec8.bin` (`4.3K` each): Raw and descrambled 4352-byte sample NAND pages from initial NAND driver verification.

### B. `tmp_probes/` (Copied from `/tmp/` Diagnostic & Bisect Runs)
- `tethered_boot_stock_a.py` (`2.6K`): Minimal `active_slot=0` only (`0x014B4` + `0x41E0EE20` + `ICIALLU`) — booted stock `boot_a.bin` to **green**.
- `tethered_boot_cmdline_only.py` (`3.9K`): Added `0x41E34599` (`selinux=0 panic=5`) — booted stock `boot_a.bin` to **green**.
- `tethered_boot_wdt_only.py` (`4.1K`): Added `0x41E12D5C` (`mtk_wdt_disable`) — booted stock `boot_a.bin` to **green**.
- `tethered_boot_1d06_only.py` (`4.3K`): Added `0x41E11D06` (`sha256(boot_hdr)` bypass) — booted stock `boot_a.bin` to **green**.
- `tethered_boot_clean_verify.py` (`4.5K`): Tested `0x41E11D84`, `0x41E1157C`, `0x41E11588`, `0x41E1158C` on stock `boot_a.bin` (stayed **cyan full**, leading to the `0x41E11598` fix).
- `tethered_boot_wdt_test.py` (`4.4K`) & `tethered_boot_wdt_1598.py` (`4.6K`): WDT split tests (`selinux=0 panic=5` without `initcall_blacklist`).
- `tethered_boot_abort_test.py` (`4.7K`): Patched `0x41E1D304` -> `mtk_wdt_sw_reset` (`0x41E12DE0`) (no reboot, proved `boot_linux` did not abort there).
- `tethered_boot_d8a4_test.py` (`4.7K`): Patched `0x41E1D8A4` (`bl boot_linux`) -> `0x41E12DE0` (blinked cyan & rebooted to `boot_b`).
- `tethered_boot_jump_test.py` (`4.7K`): Patched `0x41E1D278` (`ldr r5; blx r5`) -> `0x41E12DE0` (blinked cyan & rebooted to `boot_b`, proving `lk_a` reaches `blx r5`).
- `tethered_boot_1598_probe.py` (`4.8K`): Combined `0x41E11598` + `0x41E1D278` -> `0x41E12DE0` (rebooted to normal `boot_b`).
- `init_min_probe` (`921` B) & `init_reboot_only` (`235` B): Minimal `/init` scripts for NAND log + `sysrq-b`/`reboot -f` testing.
- `ramdisk_min_reboot.cpio.gz` (`868K`): Minimal `888,464`-byte initramfs with `busybox`, musl libc, `/dev/console`, `/dev/null`, and `init_reboot_only`.
- `read_diag.py` (`2.9K`): Reads both `0x2100..0x2110` (`boot_a` diag) and `0x0C40..0x0C50` (`reserve3`) via `sram_nand_dumper`.
- `reserve3_raw0.txt` (`128K`) & `reserve3_dec1.txt` (`128K`): Latest NAND read-back dumps confirming `0x2100..0x2110` and `0x0C40..0x0C50` are empty (`0xFF` raw).

### C. Rootfs, Ramdisks, Boot Images & Utilities (Local Lab Only)
- `boot_a_custom.bin`, `boot_a_stockrd.bin`, `boot_a_test.bin`: Built Android boot images for `boot_a`.
- `ramdisk_*.cpio.gz`: `ramdisk_open.cpio.gz` (`3.1M`), `ramdisk_rd_test.cpio.gz` (`3.6M`), `ramdisk_min_diag.cpio.gz` (`868K`), `ramdisk_stockrd.cpio.gz` (`2.7M`), `ramdisk_min.cpio.gz` (`871K`), `ramdisk_slim.cpio.gz` (`5.6M`), `ramdisk_alpine.cpio.gz` (`7.5M`), `ramdisk_custom.cpio.gz` (`9.4M`).
- `rootfs/`, `rootfs_open/`, `rootfs_slim/`, `rd_root_test/`, `stock_rd/`, `minrd/`, `min_diag/`, `adbd_tmp/`: Extracted/staged rootfs trees.
- `pulled/`: Stock `.ko` kernel modules and MT7668 Wi-Fi firmware pulled from the device.
- `init_open`, `init_new`, `watchdog_keeper.c`, `watchdog_keeper`, `make_wdt_keeper.py`, `read_reserve3.py`, `dump_ram_console.py`, `check_reserve3.py`, `wpa_conf_new`, `qemu-arm-static`, `Offline Echo Dot Usage - Google Gemini.pdf`.

