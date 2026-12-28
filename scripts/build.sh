#!/usr/bin/env bash
set -euo pipefail

WORK="${PWD}/work"
OUT="${PWD}/out"
mkdir -p "$WORK" "$OUT"

BEGONIA_VER="v0.2.1"
BEGONIA_BASE="https://github.com/eyesblue/begonia-linux/releases/download/${BEGONIA_VER}"

WILDOS_TAG="v2026.12.17.1335"
WILDOS_ZIP="wildos-oneplus-fajita-2026.12.17.1335.zip"
WILDOS_URL="https://github.com/wildorigins/wildos-mobile/releases/download/${WILDOS_TAG}/${WILDOS_ZIP}"

log() { echo "===> $*"; }

log "Checking system tools"
which simg2img img2simg fsck.erofs mkfs.ext4 cpio gzip unzip curl python3 || true

log "Downloading AOSP mkbootimg tools"
rm -rf "$WORK/mkbootimg"
git clone --depth 1 https://android.googlesource.com/platform/system/tools/mkbootimg "$WORK/mkbootimg"
chmod +x "$WORK/mkbootimg/mkbootimg.py" "$WORK/mkbootimg/unpack_bootimg.py"

log "Downloading begonia-linux ${BEGONIA_VER} assets"
mkdir -p "$WORK/begonia"
curl -sSL -f -o "$WORK/begonia/begonia-csot-boot.img" "${BEGONIA_BASE}/begonia-csot-boot.img"
curl -sSL -f -o "$WORK/begonia/begonia-tianma-boot.img" "${BEGONIA_BASE}/begonia-tianma-boot.img"
curl -sSL -f -o "$WORK/begonia/begonia-csot-rootfs.img" "${BEGONIA_BASE}/begonia-csot-rootfs.img"
curl -sSL -f -o "$WORK/begonia/vbmeta-disabled.img" "${BEGONIA_BASE}/vbmeta-disabled.img"

log "Downloading Wild OS Mobile ${WILDOS_TAG} (${WILDOS_ZIP})"
mkdir -p "$WORK/wildos"
curl -sSL -f -o "$WORK/wildos/${WILDOS_ZIP}" "${WILDOS_URL}"
unzip -q -o "$WORK/wildos/${WILDOS_ZIP}" -d "$WORK/wildos/extracted"
log "Contents of Wild OS Mobile zip:"
ls -lhR "$WORK/wildos/extracted"

# Find system image inside Wild OS zip (prefer system*.img / *.erofs over userdata.img)
SYS_IMG="$(find "$WORK/wildos/extracted" -type f \( -name 'system*.img' -o -name '*.erofs' \) | head -n 1)"
if [ -z "$SYS_IMG" ]; then
  SYS_IMG="$(find "$WORK/wildos/extracted" -type f -name 'userdata.img' | head -n 1)"
fi
if [ -z "$SYS_IMG" ]; then
  echo "ERROR: Could not find system or userdata image in Wild OS zip!"
  exit 1
fi
log "Found Wild OS image: $SYS_IMG"
file "$SYS_IMG" || true

# Convert sparse image if needed
RAW_SYS="$WORK/wildos/system.raw"
if file "$SYS_IMG" | grep -qi "Android sparse image"; then
  log "Converting sparse image to raw"
  simg2img "$SYS_IMG" "$RAW_SYS"
else
  cp "$SYS_IMG" "$RAW_SYS"
fi
file "$RAW_SYS" || true

# Extract filesystem (supports direct EROFS, direct ext4, or GPT disk image containing EROFS/ext4)
ROOTFS="$WORK/rootfs"
rm -rf "$ROOTFS"
mkdir -p "$ROOTFS" "$WORK/mnt_sys"
log "Extracting Wild OS Mobile filesystem"
if file "$RAW_SYS" | grep -qi "EROFS"; then
  fsck.erofs --extract="$ROOTFS" "$RAW_SYS"
elif sudo mount -o loop,ro "$RAW_SYS" "$WORK/mnt_sys" 2>/dev/null; then
  sudo cp -a "$WORK/mnt_sys/." "$ROOTFS/"
  sudo umount "$WORK/mnt_sys"
else
  # Might be a GPT/MBR disk image or EROFS with trailing dm-verity hash tree
  if fsck.erofs --extract="$ROOTFS" "$RAW_SYS" 2>/dev/null; then
    log "Extracted EROFS directly (with trailing metadata)"
  else
    log "Trying as partitioned disk image via losetup"
    SYS_LOOP="$(sudo losetup -fP --show "$RAW_SYS")"
    lsblk -o NAME,SIZE,FSTYPE,LABEL,PARTLABEL "$SYS_LOOP" || true
    mkdir -p "$WORK/mnt_sys"
    EXTRACTED=0
    for p in "${SYS_LOOP}"p*; do
      [ -b "$p" ] || continue
      if file -s "$p" | grep -qi "EROFS"; then
        log "Extracting EROFS from $p"
        fsck.erofs --extract="$ROOTFS" "$p"
        EXTRACTED=1
        break
      elif sudo mount -o ro "$p" "$WORK/mnt_sys" 2>/dev/null; then
        log "Copying mounted filesystem from $p"
        ls -la "$WORK/mnt_sys"
        sudo cp -a "$WORK/mnt_sys/." "$ROOTFS/"
        sudo umount "$WORK/mnt_sys"
        EXTRACTED=1
        break
      fi
    done
    sudo losetup -d "$SYS_LOOP"
    if [ "$EXTRACTED" -ne 1 ]; then
      echo "ERROR: Could not extract filesystem from $RAW_SYS"
      exit 1
    fi
  fi
fi

log "Top-level extracted Wild OS rootfs:"
ls -la "$ROOTFS"

# Wild OS keeps /usr at root of erofs or full tree — normalize layout
if [ ! -d "$ROOTFS/usr" ] && [ -d "$ROOTFS/bin" ] && [ -d "$ROOTFS/lib" ] && [ -d "$ROOTFS/share" ]; then
  log "Detected /usr-only erofs image — normalizing into full rootfs layout"
  mkdir -p "$WORK/full_rootfs/usr"
  mv "$ROOTFS"/* "$WORK/full_rootfs/usr/"
  rm -rf "$ROOTFS"
  mv "$WORK/full_rootfs" "$ROOTFS"
fi

# Ensure standard FHS symlinks (usrmerge)
for d in bin sbin lib; do
  if [ ! -e "$ROOTFS/$d" ] && [ -d "$ROOTFS/usr/$d" ]; then
    ln -s "usr/$d" "$ROOTFS/$d"
  fi
done
mkdir -p "$ROOTFS"/{dev,proc,sys,run,tmp,etc,var,home,root,mnt,media,boot,opt}
chmod 1777 "$ROOTFS/tmp"

# Populate /etc, /var, /home from /usr/share/factory if present
if [ -d "$ROOTFS/usr/share/factory" ]; then
  log "Populating /etc, /var, /home from /usr/share/factory"
  for sub in etc var home; do
    if [ -d "$ROOTFS/usr/share/factory/$sub" ]; then
      cp -rn "$ROOTFS/usr/share/factory/$sub/." "$ROOTFS/$sub/" || true
    fi
  done
fi

# Mount begonia-csot-rootfs.img to harvest proven kernel modules, firmware, and device configs
log "Extracting begonia-linux kernel modules, firmware, and hardware configs"
RAW_BEG="$WORK/begonia/begonia-rootfs.raw"
if file "$WORK/begonia/begonia-csot-rootfs.img" | grep -qi "Android sparse image"; then
  simg2img "$WORK/begonia/begonia-csot-rootfs.img" "$RAW_BEG"
else
  cp "$WORK/begonia/begonia-csot-rootfs.img" "$RAW_BEG"
fi

mkdir -p "$WORK/mnt_beg"
# begonia-csot-rootfs.img can be a partitioned disk image (MBR/GPT) or direct ext4
LOOP_DEV=""
if sudo mount -o loop,ro "$RAW_BEG" "$WORK/mnt_beg" 2>/dev/null; then
  BEG_ROOT="$WORK/mnt_beg"
else
  LOOP_DEV="$(sudo losetup -fP --sector-size 4096 --show "$RAW_BEG" 2>/dev/null || sudo losetup -fP --show "$RAW_BEG")"
  sudo partprobe "$LOOP_DEV" 2>/dev/null || true
  sleep 1
  log "Attached begonia disk image to $LOOP_DEV (file: $(file -b "$RAW_BEG"))"
  lsblk -o NAME,SIZE,FSTYPE,LABEL,PARTLABEL "$LOOP_DEV" || true
  # Mount the root ext4 partition (largest/last partition containing lib/modules)
  ROOT_PART=""
  for p in "${LOOP_DEV}"p2 "${LOOP_DEV}"p3 "${LOOP_DEV}"p1; do
    if [ -b "$p" ] && sudo mount -o ro "$p" "$WORK/mnt_beg" 2>/dev/null; then
      if [ -d "$WORK/mnt_beg/lib/modules" ] || [ -d "$WORK/mnt_beg/usr/lib/modules" ]; then
        ROOT_PART="$p"
        break
      fi
      sudo umount "$WORK/mnt_beg"
    fi
  done
  if [ -z "$ROOT_PART" ]; then
    log "Trying sector-size 512 fallback with fdisk inspection"
    sudo losetup -d "$LOOP_DEV" || true
    LOOP_DEV="$(sudo losetup -fP --show "$RAW_BEG")"
    sudo fdisk -l "$LOOP_DEV" || true
    echo "ERROR: Could not find begonia root partition!"
    exit 1
  fi
  BEG_ROOT="$WORK/mnt_beg"
fi

log "Copying begonia 7.4 kernel modules and firmware"
rm -rf "$ROOTFS/usr/lib/modules" "$ROOTFS/usr/lib/firmware"
mkdir -p "$ROOTFS/usr/lib/modules" "$ROOTFS/usr/lib/firmware"
if [ -d "$BEG_ROOT/usr/lib/modules" ]; then
  cp -a "$BEG_ROOT/usr/lib/modules/." "$ROOTFS/usr/lib/modules/"
elif [ -d "$BEG_ROOT/lib/modules" ]; then
  cp -a "$BEG_ROOT/lib/modules/." "$ROOTFS/usr/lib/modules/"
fi

if [ -d "$BEG_ROOT/usr/lib/firmware" ]; then
  cp -a "$BEG_ROOT/usr/lib/firmware/." "$ROOTFS/usr/lib/firmware/"
elif [ -d "$BEG_ROOT/lib/firmware" ]; then
  cp -a "$BEG_ROOT/lib/firmware/." "$ROOTFS/usr/lib/firmware/"
fi

# Copy essential begonia hardware configs if present
for f in \
  etc/udev/rules.d/60-begonia-usb-runtime-pm.rules \
  etc/udev/rules.d/99-begonia-iio-sensor-proxy.rules \
  etc/modules-load.d/begonia.conf \
  etc/NetworkManager/conf.d/ethernet-mac.conf \
  etc/NetworkManager/conf.d/mediatek-wifi-unmanaged.conf \
  etc/NetworkManager/conf.d/wifi-powersave.conf \
  usr/bin/mediatek-wifi.sh \
  usr/lib/systemd/system/mediatek-wifi.service
do
  if [ -e "$BEG_ROOT/$f" ]; then
    mkdir -p "$ROOTFS/$(dirname "$f")"
    cp -a "$BEG_ROOT/$f" "$ROOTFS/$f"
    log "Copied $f"
  fi
done

if [ -d "$BEG_ROOT/usr/share/alsa/ucm2/MediaTek" ]; then
  mkdir -p "$ROOTFS/usr/share/alsa/ucm2"
  cp -a "$BEG_ROOT/usr/share/alsa/ucm2/MediaTek" "$ROOTFS/usr/share/alsa/ucm2/"
  log "Copied MediaTek ALSA UCM2 audio configs"
fi

# Extract Alpine arm64 busybox + musl loader for our clean initramfs (zero external downloads!)
mkdir -p "$WORK/beg_busybox/bin" "$WORK/beg_busybox/lib"
if [ -f "$BEG_ROOT/bin/busybox" ]; then
  cp -a "$BEG_ROOT/bin/busybox" "$WORK/beg_busybox/bin/busybox"
elif [ -f "$BEG_ROOT/usr/bin/busybox" ]; then
  cp -a "$BEG_ROOT/usr/bin/busybox" "$WORK/beg_busybox/bin/busybox"
fi
cp -a "$BEG_ROOT"/lib/ld-musl-aarch64.so* "$WORK/beg_busybox/lib/" 2>/dev/null || true
cp -a "$BEG_ROOT"/usr/lib/ld-musl-aarch64.so* "$WORK/beg_busybox/lib/" 2>/dev/null || true
ls -la "$WORK/beg_busybox/bin" "$WORK/beg_busybox/lib" || true

# Copy modules backup
cp -a "$BEG_ROOT/usr/lib/modules" "$WORK/beg_modules" 2>/dev/null || cp -a "$BEG_ROOT/lib/modules" "$WORK/beg_modules"

sudo umount "$WORK/mnt_beg"
if [ -n "$LOOP_DEV" ]; then
  sudo losetup -d "$LOOP_DEV"
fi

# Write begonia modules-load fallback
mkdir -p "$ROOTFS/etc/modules-load.d"
cat > "$ROOTFS/etc/modules-load.d/begonia-wildos.conf" <<'EOF'
panfrost
novatek_nvt_ts_spi
backlight_lm36274
EOF

# Disable Pixel/Qualcomm/verity/A-B services that would hang on begonia
log "Disabling oriole/gs101/A-B-specific services"
for svc in \
  wildos-usb-bridge.service \
  wildos-ab-mark.service \
  wildos-update.service \
  wildos-verity.service \
  pixel-firmware.service \
  google-oriole-firmware.service \
  fajita-sensor-files.service \
  fajita-modem-files.service \
  hexagonrpcd.service \
  qbootctl.service \
  rmtfs.service \
  tqftpserv.service \
  pd-mapper.service \
  systemd-cryptsetup@userdata.service
do
  rm -f "$ROOTFS/etc/systemd/system/multi-user.target.wants/$svc" \
        "$ROOTFS/etc/systemd/system/sysinit.target.wants/$svc" \
        "$ROOTFS/etc/systemd/system/local-fs.target.wants/$svc" || true
done

# Enable mediatek-wifi if copied
if [ -f "$ROOTFS/usr/lib/systemd/system/mediatek-wifi.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf /usr/lib/systemd/system/mediatek-wifi.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/mediatek-wifi.service"
fi

# Write clean /etc/fstab for writable userdata rootfs
cat > "$ROOTFS/etc/fstab" <<'EOF'
LABEL=wildos-root / ext4 defaults,noatime,errors=remount-ro 0 1
tmpfs /tmp tmpfs defaults,nosuid,nodev 0 0
EOF

# Ensure basic hostname & hosts
echo "wildos-begonia" > "$ROOTFS/etc/hostname"
cat > "$ROOTFS/etc/hosts" <<'EOF'
127.0.0.1 localhost wildos-begonia
::1 localhost ip6-localhost ip6-loopback
EOF

# Create writable ext4 rootfs image sized to content + 1.5 GiB headroom
log "Building ext4 rootfs image"
CONTENT_MB="$(du -sm "$ROOTFS" | awk '{print $1}')"
IMG_MB=$((CONTENT_MB + 1536))
log "Rootfs content: ${CONTENT_MB} MiB -> creating ${IMG_MB} MiB ext4 image"

RAW_ROOTFS_IMG="$WORK/begonia-wildos-rootfs.raw"
truncate -s "${IMG_MB}M" "$RAW_ROOTFS_IMG"
mkfs.ext4 -F -L wildos-root -b 4096 -d "$ROOTFS" "$RAW_ROOTFS_IMG"
e2fsck -fy "$RAW_ROOTFS_IMG" || true

log "Converting rootfs image to Android sparse format"
img2simg "$RAW_ROOTFS_IMG" "$OUT/begonia-wildos-rootfs.img"

# Build boot images for BOTH CSOT and Tianma panels
# Reuse begonia-linux v0.2.1's exact kernel, DTB, recovery_dtbo, offsets, and header v2,
# swapping in a clean busybox initramfs that mounts LABEL=wildos-root and switch_roots to systemd.
log "Unpacking begonia-linux boot images and inspecting layout"
for panel in csot tianma; do
  UNPACK="$WORK/unpack_${panel}"
  rm -rf "$UNPACK"
  mkdir -p "$UNPACK"
  python3 "$WORK/mkbootimg/unpack_bootimg.py" \
    --boot_img "$WORK/begonia/begonia-${panel}-boot.img" \
    --out "$UNPACK" > "$UNPACK/info.txt"
  cat "$UNPACK/info.txt"

  # Check ramdisk format and unpack
  log "Ramdisk format for ${panel}: $(file -b "$UNPACK/ramdisk")"
  INITRD_DIR="$WORK/initrd_${panel}"
  rm -rf "$INITRD_DIR"
  mkdir -p "$INITRD_DIR"
  (
    cd "$INITRD_DIR"
    if file "$UNPACK/ramdisk" | grep -qi zstd; then
      zstd -dc "$UNPACK/ramdisk" | cpio -idmu 2>/dev/null || true
    elif file "$UNPACK/ramdisk" | grep -qi gzip; then
      gzip -dc "$UNPACK/ramdisk" | cpio -idmu 2>/dev/null || true
    elif file "$UNPACK/ramdisk" | grep -qi lz4; then
      lz4 -dc "$UNPACK/ramdisk" | cpio -idmu 2>/dev/null || true
    elif file "$UNPACK/ramdisk" | grep -qi xz; then
      xz -dc "$UNPACK/ramdisk" | cpio -idmu 2>/dev/null || true
    else
      cpio -idmu < "$UNPACK/ramdisk" 2>/dev/null || true
    fi
  )
  log "Extracted ${panel} initramfs top-level:"
  ls -la "$INITRD_DIR" | head -n 20
  # Check if busybox exists in begonia's initramfs (may be in usr/bin/busybox or bin/busybox or sbin/)
  BB="$(find "$INITRD_DIR" -name 'busybox' -type f | head -n 1 || true)"
  # Build a guaranteed working arm64 static busybox /init inside our initramfs
  # (keeps begonia's early kernel modules if present in unpacked ramdisk)
  mkdir -p "$INITRD_DIR/bin" "$INITRD_DIR/sbin" "$INITRD_DIR/proc" "$INITRD_DIR/sys" "$INITRD_DIR/dev" "$INITRD_DIR/run" "$INITRD_DIR/newroot"
  if [ -z "$BB" ]; then
    log "No busybox in begonia initramfs — copying arm64 busybox + musl loader harvested from begonia rootfs"
    cp -a "$WORK/beg_busybox/bin/busybox" "$INITRD_DIR/bin/busybox"
    cp -a "$WORK/beg_busybox/lib/." "$INITRD_DIR/lib/"
    chmod 755 "$INITRD_DIR/bin/busybox"
    for applet in sh mount umount switch_root mkdir sleep ls cat grep blkid seq rm ln cp modprobe insmod dmesg mknod; do
      ln -sf busybox "$INITRD_DIR/bin/$applet"
    done
    # Copy essential storage/fs modules into initramfs so LABEL=wildos-root is always visible
    if [ -d "$WORK/beg_modules" ]; then
      mkdir -p "$INITRD_DIR/lib/modules"
      cp -a "$WORK/beg_modules/." "$INITRD_DIR/lib/modules/"
    fi
  fi
  if true; then
    log "Patching /init for Wild OS Mobile (LABEL=wildos-root)"
    cat > "$INITRD_DIR/init" <<'INITEOF'
#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

mount -t devtmpfs devtmpfs /dev 2>/dev/null || true
mount -t proc proc /proc 2>/dev/null || true
mount -t sysfs sysfs /sys 2>/dev/null || true
mkdir -p /dev/pts /run /newroot
mount -t devpts devpts /dev/pts 2>/dev/null || true

echo "=== Wild OS Mobile (begonia) initramfs ==="

# Load essential early modules if present
if [ -d /lib/modules ]; then
  for m in ufs_mediatek_mod phy_mtk_ufs ext4 erofs dm_mod; do
    modprobe "$m" 2>/dev/null || true
  done
fi

# Find root partition by label wildos-root or partlabel userdata
ROOT_DEV=""
for i in $(seq 1 30); do
  if [ -b /dev/disk/by-label/wildos-root ]; then
    ROOT_DEV="/dev/disk/by-label/wildos-root"
    break
  fi
  if [ -b /dev/disk/by-partlabel/userdata ]; then
    ROOT_DEV="/dev/disk/by-partlabel/userdata"
    break
  fi
  for dev in /dev/sda* /dev/mmcblk*p*; do
    [ -b "$dev" ] || continue
    if blkid "$dev" 2>/dev/null | grep -q 'wildos-root'; then
      ROOT_DEV="$dev"
      break 2
    fi
  done
  sleep 0.5
done

if [ -z "$ROOT_DEV" ]; then
  echo "ERROR: Could not find wildos-root / userdata partition!"
  ls -la /dev/sd* /dev/disk/by-* 2>/dev/null || true
  exec /bin/sh
fi

echo "Mounting root: $ROOT_DEV"
mount -t ext4 -o rw,noatime "$ROOT_DEV" /newroot || {
  echo "ERROR: Failed to mount $ROOT_DEV!"
  exec /bin/sh
}

# Check init exists
INIT_BIN="/sbin/init"
[ -x "/newroot/usr/lib/systemd/systemd" ] && INIT_BIN="/usr/lib/systemd/systemd"
[ -x "/newroot$INIT_BIN" ] || {
  echo "ERROR: $INIT_BIN not found in rootfs!"
  ls -la /newroot /newroot/sbin /newroot/usr/lib/systemd 2>/dev/null || true
  exec /bin/sh
}

mount --move /dev /newroot/dev 2>/dev/null || true
mount --move /proc /newroot/proc 2>/dev/null || true
mount --move /sys /newroot/sys 2>/dev/null || true
mount --move /run /newroot/run 2>/dev/null || true

echo "Switching root to $INIT_BIN..."
exec switch_root /newroot "$INIT_BIN"
exec /bin/sh
INITEOF
    chmod 755 "$INITRD_DIR/init"

    (cd "$INITRD_DIR" && find . | cpio -H newc -o 2>/dev/null | gzip -9 > "$WORK/ramdisk-${panel}.cpio.gz")
  else
    log "WARNING: busybox not found in ${panel} initramfs; keeping original ramdisk"
    cp "$UNPACK/ramdisk" "$WORK/ramdisk-${panel}.cpio.gz"
  fi

  # Extract cmdline and rebuild boot.img with exact begonia header v2 offsets
  CMDLINE="bootopt=64S3,32N2,64N2 fbcon=font:TER16x32 consoleblank=300 mem_sleep_default=s2idle loglevel=4"
  MKARGS=(
    --header_version 2
    --base 0x40078000
    --kernel_offset 0x00008000
    --ramdisk_offset 0x07c08000
    --second_offset 0xbff88000
    --tags_offset 0x0bc08000
    --dtb_offset 0x0bc08000
    --pagesize 2048
    --kernel "$UNPACK/kernel"
    --ramdisk "$WORK/ramdisk-${panel}.cpio.gz"
    --cmdline "$CMDLINE"
    --output "$OUT/begonia-wildos-${panel}-boot.img"
  )
  [ -f "$UNPACK/dtb" ] && MKARGS+=(--dtb "$UNPACK/dtb")
  [ -f "$UNPACK/recovery_dtbo" ] && MKARGS+=(--recovery_dtbo "$UNPACK/recovery_dtbo")

  python3 "$WORK/mkbootimg/mkbootimg.py" "${MKARGS[@]}"
  log "Built $OUT/begonia-wildos-${panel}-boot.img"
done

cp "$WORK/begonia/vbmeta-disabled.img" "$OUT/vbmeta-disabled.img"

cd "$OUT"
sha256sum *.img > SHA256SUMS
log "Final outputs:"
ls -lh "$OUT"
cat "$OUT/SHA256SUMS"
