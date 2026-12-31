# MediaTek MT6785 Modem (`begonia`) Hardware Map (Linux 7.4)

Read-only inventory captured from the live Redmi Note 8 Pro (`wildos-begonia`, Linux `7.4.0 #10-postmarketos-mediatek-mt6785`).
**Do NOT overwrite** `nvram`, `nvdata`, `nvcfg`, `protect1`, or `protect2` (they contain IMEI and RF calibrations).

## 1. Current Status on Mainline Linux 7.4

- `mmcli -L`: `No modems were found`
- No `/dev/ccci*`, `/dev/md*`, or `/dev/wwan*` device nodes exist.
- Mainline Linux has no MediaTek `eccci` / `md1img` remoteproc driver.
- Upstream porting reference (`eyesblue/begonia-linux`, `docs/porting/NOT-SUPPORTED.md`, **NS-01**):
  - Regulators `vmodem`, `vsram_md`, `vaud18`, `vrf18`, `vbif28`, `vapu` are intentionally kept **`always-on`**.
  - Disabling `vmodem` causes an SoC reset loop ~30s after boot.

## 2. Reserved Memory (`DT /reserved-memory/`)

| Node | Base Address | Size |
| --- | --- | --- |
| `mblock-18-ccci_tag_mem` | `0x00bff60000` | `0x00010000` (`0.06 MiB`) |
| `mblock-19-md_mem_usage` | `0x00ac000000` | `0x10000000` (`256.00 MiB`) |
| `mblock-20-ap_md_nc_smem` | `0x008e000000` | `0x01770000` (`23.44 MiB`) |
| `mblock-21-ap_md_c_smem` | `0x008c000000` | `0x00d80000` (`13.50 MiB`) |

## 3. Modem & Calibration Partitions

| Partition | Block Device | Size | Notes |
| --- | --- | --- | --- |
| `md1img` | `/dev/sdc19` | `157286400` (`150.0 MiB`) | Modem firmware image (`MTK_IMG_HDR`) |
| `nvram` | `/dev/sdc18` | `67108864` (`64.0 MiB`) | Calibration / IMEI (backup only!) |
| `nvdata` | `/dev/sdc8` | `67108864` (`64.0 MiB`) | NVRAM data (backup only!) |
| `nvcfg` | `/dev/sdc7` | `33554432` (`32.0 MiB`) | NVRAM config (backup only!) |
| `protect1` | `/dev/sdc11` | `8388608` (`8.0 MiB`) | Protected calibration data |
| `protect2` | `/dev/sdc12` | `8388608` (`8.0 MiB`) | Protected calibration data |
| `scp1` / `scp2` | `/dev/sdc23` / `sdc24` | — | Sensor Hub coprocessor firmware |
| `spmfw` | `/dev/sdc21` | — | System Power Manager firmware |
| `sspm_1` / `sspm_2` | `/dev/sdc25` / `sdc26` | — | Secure System Power Manager firmware |
| `tee1` / `tee2` | `/dev/sdc37` / `sdc38` | — | TrustZone / TEE |

## 4. `md1img` First Header (`0x00..0x1f`)

```text
000000 88 16 88 58 10 26 8b 01 6d 64 31 72 6f 6d 00 00  >...X.&..md1rom..<
000010 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00  >................<
```

- Magic: `0x58881688` (standard MediaTek `MTK_IMG_HDR`, little-endian)
- First section name: `md1rom`
- First section size: `0x018b2610` (`25,896,464` bytes, ~`24.7 MiB`)

### Full `md1img` Section Table (24 sections, read-only parse)

| # | Offset | Size | Name |
| ---: | --- | --- | --- |
| 0 | `0x00000000` | `24.70 MiB` | `md1rom` (signed w/ `cert1`+`cert2`) |
| 1–2 | `0x018b2810` | `1709 B` / `957 B` | `cert1` / `cert2` |
| 3 | `0x018b3680` | `1.70 MiB` | `md1drdi` (signed w/ `cert1`+`cert2`) |
| 4–5 | `0x01a660a0` | `1709 B` / `957 B` | `cert1` / `cert2` |
| 6 | `0x01a66f10` | `6.45 MiB` | `md1dsp` (signed w/ `cert1`+`cert2`) |
| 7–8 | `0x020db230` | `1709 B` / `957 B` | `cert1` / `cert2` |
| 9–16 | `0x020dc0a0` | `2–10 KiB` each | `md1_filter*` / `md1_emfilter` |
| 17 | `0x020ee3a0` | `1.05 MiB` | `md1_dbginfodsp` |
| 18 | `0x021f9f70` | `0.92 MiB` | `md1_dbginfo` |
| 19 | `0x022e52e0` | `0.49 MiB` | `md1_mddbmeta` |
| 20 | `0x02361e60` | `0.33 MiB` | `md1_mddbmetaodb` |
| 21 | `0x023b5dc0` | `15.42 MiB` | `md1_mddb` |
| 22 | `0x03321be0` | `7.69 MiB` | `md1_mdmlayout` |
| 23 | `0x03ad1440` | `806 B` | `md1_file_map` |

## 5. Active Modem-Related Regulators

| Regulator | State | Voltage |
| --- | --- | --- |
| `vmodem` | `enabled` | `0.875 V` |
| `vsram_md` | `enabled` | `0.994 V` |
| `vrf18` | `enabled` | `1.800 V` |
| `vaud18` | `enabled` | `1.800 V` |
| `vbif28` | `enabled` | `2.800 V` |
| `vapu` | `enabled` | `0.825 V` |
| `vrf12` | `disabled` | `1.200 V` |
| `vrfck` | `disabled` | `1.600 V` |

## 6. Porting Reference & Future Plan

1. **Back up first (off-device):** `boot`, `md1img`, `nvram`, `nvdata`, `nvcfg`, `protect1`, `protect2`.
2. **Stage 1 (implemented, read-only):** `drivers/mtk-eccci/` (`mtk_eccci.ko` safe probe):
   - Discovers `/reserved-memory/mblock-{18..21}*` from Device Tree without mapping or writing modem RAM.
   - Read-only, bounds-checked `MTK_IMG_HDR` parser (`md1img_parser.c`) shared with userspace test/dump tool `drivers/mtk-eccci/tools/md1img_dump`.
   - Exposes `status`, `reserved_mem`, `md1img_sections`, and `rescan` under `/sys/kernel/debug/mtk_eccci/` and read-only sysfs attributes.
   - Explicitly refuses to open `nvram`, `nvdata`, `nvcfg`, `protect1`, `protect2`, and never touches modem regulators (`vmodem`, `vsram_md`, etc.).
   - CI workflow: `.github/workflows/build-eccci.yml` (runs parser self-tests, cross-compiles `md1img_dump-arm64`, validates `mt6785-begonia-eccci-probe.dtbo`, and compile-checks `mtk_eccci.ko`).
3. **Stage 2 (in progress, safe foundation):** `ccci_shm.h` / `ccci_shm.c`:
   - Verified off-device read-only backup of `md1img`, `nvram`, `nvdata`, `nvcfg`, `protect1`, `protect2` captured with `SHA256SUMS` (never committed to git).
   - Standard 16-byte `struct ccci_header` + lock-free SPSC shared-memory ring buffer (`ccci_ring_*`) + MT6785 channel map including `CCCI_UART2_RX/TX` (AT/SIM) and `ccci_build_at_frame()`.
   - Read-only `eccci_build_load_plan()` exposed via `/sys/kernel/debug/mtk_eccci/load_plan` to verify `md1rom`/`md1drdi`/`md1dsp`/`cert*` fit in `mblock-19-md_mem_usage` before any hardware RAM mapping.
   - Next in Stage 2: MD1 boot/CLDMA/AP2MD mailbox bring-up from MediaTek `4.14` `eccci`, `/dev/ttyC*` AT port, and `ccmni` netdev.
4. **Stage 3 (in progress, exact MT6785 register map):** `mt6785_modem_hw.h` + `ccci_hif_ccif.c`:
   - Extracted from Xiaomi `begonia` 4.14 (`Saikrishna1504/kernel_xiaomi_mt6785`): `mediatek,mdhif_type = 6` (`CCIF0 | DPMAIF`, **not** legacy CLDMA).
   - `ap_ccif0`: `0x10209000` (IRQ `GIC_SPI 174`), `md_ccif0`: `0x1020a000` (IRQ `GIC_SPI 175`), `MDWDT` (`GIC_SPI 77`), `DPMAIF` (`0x10014000`..`0x1022e000`, IRQ `GIC_SPI 199`).
   - `MD1_CFG_BOOT_STATS`: `0x1020e300`, `MD1_BOOT_STATS_SELECT`: `0x1020e700`, `MD_RGU_BASE`: `0x200f0100`, ATF SMC `MTK_SIP_KERNEL_CCCI_GET_INFO`.
   - Exposes read-only `hw_map` and gated `ccif0_ro` (`map_ccif_ro=1`) in debugfs.
   - Verified mainline Linux `7.4` DT binding IDs (`eyesblue/begonia-linux`):
     - `MT6785_POWER_DOMAIN_MD = 4` (`syscon@10006000/power-controller`, live `off-0`)
     - `CLK_INFRA_CCIF_AP = 43`, `CLK_INFRA_CCIF_MD = 46`, `CLK_INFRA_DPMAIF = 101` (`clock-controller@10001000`), `CLK_TOP_DPMAIF = 108` (`clock-controller@10000000`)
     - Live bootloader `/md_attr_node`: `md_drdi_rf_set_idx = 19 (0x13)`, `md_product_name_model_id = 0x0f0f0f0f`
   - Verified live on `wildos-begonia` (`Linux 7.4.0`, `CONFIG_CFI=y`): `INSMOD_RC=0`, `reserved_mem_matched: 4/4`, `md1img_sections: 24`, `load_plan.fits_in_reserved_mem: true`, `ccif0_ro`/`md_ccif0_ro`/`md_stats_ro` mapped safely with zero SError/CFI faults.
5. **Stage 4 (next):** bind `mtk_eccci` to `power-domains` (`md`) & `clocks` (`infra_ccif_ap`/`infra_ccif_md`/`infra_dpmaif`) via full DTS rebuild of `begonia-linux` `7.4`, request `GIC_SPI 174` IRQ, port `md1img` boot/reset (`md_sys1_platform.c`), `/dev/ttyC0` AT port (`AT+CPIN?` / SIM), and `ccmni` netdev.
