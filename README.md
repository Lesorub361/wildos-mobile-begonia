# Wild OS Mobile for Xiaomi Redmi Note 8 Pro (`begonia`)

Experimental GitHub Actions build combining:
- **Userspace:** [Wild OS Mobile](https://github.com/wildorigins/wildos-mobile) (`v2026.12.25.1643`, Debian Trixie + `wild-shell` + `wild-compositor`)
- **Kernel, DTB, firmware & hardware configs:** [begonia-linux](https://github.com/eyesblue/begonia-linux) (`v0.2.1`, mainline Linux 7.4)

## Flash instructions (unlocked bootloader)

```sh
sha256sum -c SHA256SUMS
fastboot flash vbmeta vbmeta-disabled.img
fastboot flash boot begonia-wildos-csot-boot.img
fastboot erase userdata
fastboot flash userdata begonia-wildos-rootfs.img
fastboot reboot
```

If the screen stays black after boot, try `begonia-wildos-tianma-boot.img`.
The bootloader on `begonia` does **not** support `fastboot boot`.

## Rust Daemons & Verified Fixes (`main`)

- **Cargo workspace** (`sysmon/`, `crates/`):
  - `begonia-sysmon` — CPU/GPU/RAM/battery/app-scope telemetry (reports `0%` GPU when `suspended`)
  - `begonia-boost` — Big.LITTLE touch scheduler (`begonia-touch-fixed` → Cortex-A76 `cpu6,7`)
  - `begonia-psi-oom` — PSI memory pressure guard (`100 ms` poll)
  - `begonia-daemon` — backlight, LED, battery, CPU profiles + cached UDS IPC (`~0.28 ms` `GET`)
  - `begonia-logd` — `8 MB` in-RAM ring-buffer logger (flushes critical lines on charger)
  - `begonia-preloader` — `.desktop` index cache + `posix_fadvise` preloader
  - `begonia-sandbox` — `PR_SET_NO_NEW_PRIVS` + Landlock LSM launcher
  - `begonia-touch-fix` — Rust `SCHED_FIFO 50` split-Y touchscreen daemon calibrated from 11,196 samples (`70 ms` seam hold, `18 ms` edge frame hold, `80 ms` bounce, `490..605` Y-band)
- **Post-install fixes:** [scripts/apply-begonia-fixes.sh](scripts/apply-begonia-fixes.sh) (auto-mounts `binderfs` for Waydroid, disables `neard` / `ModemManager` / `evolution-alarm` / `PrintNotifications`, installs `begonia-fix-browser` to bypass `hardened_malloc` `madvise failure`).
- **Modem hardware map (read-only):** [docs/modem-map.md](docs/modem-map.md) (MT6785 `mblock-18..21`, partitions, `24` `md1img` sections).
