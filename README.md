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
