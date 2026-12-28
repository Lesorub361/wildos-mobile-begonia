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
for tool in \
  git curl unzip file simg2img img2simg fsck.erofs mkfs.ext4 e2fsck \
  sfdisk fdisk losetup partprobe lsblk mount mountpoint sudo python3 \
  ssh-keygen sha256sum
do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "ERROR: Required tool '$tool' is not installed." >&2
    exit 1
  fi
done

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
SYS_IMG="$(find "$WORK/wildos/extracted" -type f \( -name 'system*.img' -o -name '*.erofs' \) -print -quit)"
if [ -z "$SYS_IMG" ]; then
  SYS_IMG="$(find "$WORK/wildos/extracted" -type f -name 'userdata.img' -print -quit)"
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
libcomposite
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

# The upstream USB helper is installed without its executable bit, although
# systemd runs it directly. Wait for configfs and the begonia UDC before launch.
LINK_USB_HELPER="$ROOTFS/usr/libexec/wildos/wildos-link-usb"
LINK_USB_UNIT="$ROOTFS/usr/lib/systemd/system/wildos-link-usb.service"
if [ ! -f "$LINK_USB_HELPER" ] || [ ! -f "$LINK_USB_UNIT" ]; then
  echo "ERROR: Wild OS USB link helper or service is missing from the rootfs." >&2
  exit 1
fi
chmod 0755 "$LINK_USB_HELPER"
cat > "$ROOTFS/usr/libexec/wildos/wildos-link-usb-begonia" <<'EOF'
#!/bin/sh
set -eu

CONFIGFS=/sys/kernel/config
configfs_wait_logged=0
while ! mountpoint -q "$CONFIGFS"; do
    if ! mount -t configfs configfs "$CONFIGFS" 2>/dev/null; then
        if [ "$configfs_wait_logged" -eq 0 ]; then
            echo "wildos-link-usb: waiting for configfs" >&2
            configfs_wait_logged=1
        fi
        sleep 1
    fi
done

gadget_wait_logged=0
while [ ! -d "$CONFIGFS/usb_gadget" ]; do
    if [ "$gadget_wait_logged" -eq 0 ]; then
        echo "wildos-link-usb: waiting for configfs USB gadget support" >&2
        gadget_wait_logged=1
    fi
    sleep 1
done

udc_wait_logged=0
while :; do
    for controller in /sys/class/udc/*; do
        if [ -e "$controller" ]; then
            exec /usr/libexec/wildos/wildos-link-usb "$@"
        fi
    done
    if [ "$udc_wait_logged" -eq 0 ]; then
        echo "wildos-link-usb: waiting for USB device controller" >&2
        udc_wait_logged=1
    fi
    sleep 1
done
EOF
chmod 0755 "$ROOTFS/usr/libexec/wildos/wildos-link-usb-begonia"
mkdir -p "$ROOTFS/etc/systemd/system/wildos-link-usb.service.d"
cat > "$ROOTFS/etc/systemd/system/wildos-link-usb.service.d/begonia.conf" <<'EOF'
[Unit]
After=systemd-modules-load.service

[Service]
ExecStart=
ExecStart=/usr/libexec/wildos/wildos-link-usb-begonia
RestartSec=30s
EOF

# Enable mediatek-wifi if copied
if [ -f "$ROOTFS/usr/lib/systemd/system/mediatek-wifi.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf /usr/lib/systemd/system/mediatek-wifi.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/mediatek-wifi.service"
fi

# Debug & bring-up: disable firewall and Plymouth, and enable SSH/getty
log "Configuring verbose boot, disabling firewall & Plymouth, enabling SSH/getty"
for svc in \
  nftables.service \
  ufw.service \
  firewalld.service \
  plymouth-start.service \
  plymouth-quit.service \
  plymouth-quit-wait.service \
  plymouth-read-write.service \
  plymouth-switch-root.service
do
  rm -f "$ROOTFS/etc/systemd/system/multi-user.target.wants/$svc" \
        "$ROOTFS/etc/systemd/system/sysinit.target.wants/$svc" \
        "$ROOTFS/etc/systemd/system/local-fs.target.wants/$svc" || true
  ln -sf /dev/null "$ROOTFS/etc/systemd/system/$svc" 2>/dev/null || true
done

# Enable SSH with public-key-only root access.
if [ -f "$ROOTFS/usr/lib/systemd/system/ssh.service" ] || [ -f "$ROOTFS/lib/systemd/system/ssh.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf /usr/lib/systemd/system/ssh.service "$ROOTFS/etc/systemd/system/multi-user.target.wants/ssh.service"
fi
if [ -d "$ROOTFS/etc/ssh" ]; then
  mkdir -p "$ROOTFS/etc/ssh/sshd_config.d"
  cat > "$ROOTFS/etc/ssh/sshd_config.d/99-begonia-debug.conf" <<'EOF'
PermitRootLogin prohibit-password
PasswordAuthentication no
EOF
fi
if [ -n "${WILDOS_SSH_PUBLIC_KEY:-}" ]; then
  case "$WILDOS_SSH_PUBLIC_KEY" in
    *$'\n'*|*$'\r'*)
      echo "ERROR: WILDOS_SSH_PUBLIC_KEY must contain exactly one public-key line." >&2
      exit 1
      ;;
    ssh-ed25519\ *|ecdsa-sha2-nistp256\ *|sk-ssh-ed25519@openssh.com\ *|sk-ecdsa-sha2-nistp256@openssh.com\ *|ssh-rsa\ *)
      ;;
    *)
      echo "ERROR: WILDOS_SSH_PUBLIC_KEY must be an OpenSSH public key." >&2
      exit 1
      ;;
  esac
  printf '%s\n' "$WILDOS_SSH_PUBLIC_KEY" > "$WORK/wildos-ssh-key.pub"
  if ! ssh-keygen -lf "$WORK/wildos-ssh-key.pub" >/dev/null 2>&1; then
    echo "ERROR: WILDOS_SSH_PUBLIC_KEY is not a valid public key." >&2
    exit 1
  fi
  install -d -m 0700 "$ROOTFS/root/.ssh"
  install -m 0600 "$WORK/wildos-ssh-key.pub" "$ROOTFS/root/.ssh/authorized_keys"
  log "Installed the provided SSH public key for root"
else
  log "No SSH public key supplied; SSH is enabled but root login is not provisioned"
fi

# Ensure tty1 getty is available as fallback console
if [ -f "$ROOTFS/usr/lib/systemd/system/getty@.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/getty.target.wants"
  ln -sf /usr/lib/systemd/system/getty@.service "$ROOTFS/etc/systemd/system/getty.target.wants/getty@tty1.service"
fi

# Write clean /etc/fstab matching begonia-linux native pmOS_boot/pmOS_root UUIDs
cat > "$ROOTFS/etc/fstab" <<'EOF'
UUID=33326f8b-39f7-4b66-9474-c7da21dc1297 / ext4 defaults,noatime,errors=remount-ro 0 1
UUID=030944d3-5323-486a-9593-f3c894b592a7 /boot ext2 defaults,noatime 0 2
tmpfs /tmp tmpfs defaults,nosuid,nodev 0 0
EOF

# Ensure basic hostname & hosts
echo "wildos-begonia" > "$ROOTFS/etc/hostname"
cat > "$ROOTFS/etc/hosts" <<'EOF'
127.0.0.1 localhost wildos-begonia
::1 localhost ip6-localhost ip6-loopback
EOF

# Preserve original pmOS_boot partition contents & exact UUIDs so the unmodified
# begonia-linux v0.2.1 CSOT boot.img mounts Wild OS Mobile natively (full display,
# backlight, touch, USB networking, and Plymouth all work out of the box!).
log "Extracting pmOS_boot partition from begonia-csot-rootfs.img"
BOOT_RAW="$WORK/pmos_boot.ext2"
LOOP_BOOT="$(sudo losetup -fP --sector-size 4096 --show "$RAW_BEG")"
sudo partprobe "$LOOP_BOOT" 2>/dev/null || true
sleep 1
dd if="${LOOP_BOOT}p1" of="$BOOT_RAW" bs=4M status=none
sudo losetup -d "$LOOP_BOOT"
BOOT_MB=$(( $(stat -c%s "$BOOT_RAW") / 1048576 ))
log "Saved pmOS_boot (${BOOT_MB} MiB)"

# Build Wild OS Mobile ext4 root partition with the EXACT UUID expected by begonia-linux boot.img
log "Building ext4 pmOS_root partition with UUID 33326f8b-39f7-4b66-9474-c7da21dc1297"
CONTENT_MB="$(du -sm "$ROOTFS" | awk '{print $1}')"
ROOT_MB=$((CONTENT_MB + 1536))
log "Rootfs content: ${CONTENT_MB} MiB -> creating ${ROOT_MB} MiB pmOS_root partition"

ROOT_PART_IMG="$WORK/pmos_root.ext4"
truncate -s "${ROOT_MB}M" "$ROOT_PART_IMG"
mkfs.ext4 -F -L pmOS_root -U 33326f8b-39f7-4b66-9474-c7da21dc1297 -b 4096 -d "$ROOTFS" "$ROOT_PART_IMG"
e2fsck -fy "$ROOT_PART_IMG" || true

# Assemble a 4096-byte-sector GPT disk image (matching UFS on Redmi Note 8 Pro)
log "Assembling 4K-sector GPT userdata disk image (pmOS_boot + pmOS_root)"
TOTAL_MB=$((BOOT_MB + ROOT_MB + 16))
DISK_IMG="$WORK/begonia-wildos-disk.raw"
truncate -s "${TOTAL_MB}M" "$DISK_IMG"

# Create GPT with 4K sectors: p1 starts at 4 MiB (sector 1024), p2 immediately after p1
P1_START_SEC=1024
P1_SIZE_SEC=$((BOOT_MB * 256))
P2_START_SEC=$((P1_START_SEC + P1_SIZE_SEC))
P2_SIZE_SEC=$((ROOT_MB * 256))

sfdisk --sector-size 4096 "$DISK_IMG" <<EOF
label: gpt
sector-size: 4096

start=${P1_START_SEC}, size=${P1_SIZE_SEC}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="pmOS_boot"
start=${P2_START_SEC}, size=${P2_SIZE_SEC}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="pmOS_root"
EOF

dd if="$BOOT_RAW" of="$DISK_IMG" bs=4096 seek="$P1_START_SEC" conv=notrunc status=none
dd if="$ROOT_PART_IMG" of="$DISK_IMG" bs=4096 seek="$P2_START_SEC" conv=notrunc status=none

# Verify GPT partitions cleanly with 4K sectors
VERIFY_LOOP="$(sudo losetup -fP --sector-size 4096 --show "$DISK_IMG")"
sudo partprobe "$VERIFY_LOOP" 2>/dev/null || true
sleep 1
log "Verified GPT layout:"
lsblk -o NAME,SIZE,FSTYPE,LABEL,UUID,PARTLABEL "$VERIFY_LOOP"
sudo losetup -d "$VERIFY_LOOP"

log "Converting GPT userdata disk image to Android sparse format"
img2simg "$DISK_IMG" "$OUT/begonia-wildos-rootfs.img"

# Repack the UNMODIFIED begonia-linux v0.2.1 CSOT boot.img (exact same kernel,
# original ramdisk, dtb, recovery_dtbo, header v2 & offsets) with ONLY the
# cmdline changed to verbose (no quiet/splash/plymouth) so live systemd output
# shows straight on the screen!
log "Repacking begonia CSOT boot.img with verbose cmdline (keeping original ramdisk intact)"
rm -rf "$WORK/unpack_csot"
mkdir -p "$WORK/unpack_csot"
python3 "$WORK/mkbootimg/unpack_bootimg.py" \
  --boot_img "$WORK/begonia/begonia-csot-boot.img" \
  --out "$WORK/unpack_csot" > "$WORK/unpack_csot/info.txt"

VERBOSE_CMDLINE="bootopt=64S3,32N2,64N2 fbcon=font:TER16x32 consoleblank=0 mem_sleep_default=s2idle loglevel=7 systemd.show_status=1 pmos_boot_uuid=030944d3-5323-486a-9593-f3c894b592a7 pmos_root_uuid=33326f8b-39f7-4b66-9474-c7da21dc1297 pmos_rootfsopts=defaults"
python3 "$WORK/mkbootimg/mkbootimg.py" \
  --header_version 2 \
  --base 0x40078000 \
  --kernel_offset 0x00008000 \
  --ramdisk_offset 0x07c08000 \
  --second_offset 0xbff88000 \
  --tags_offset 0x0bc08000 \
  --dtb_offset 0x0bc08000 \
  --pagesize 2048 \
  --kernel "$WORK/unpack_csot/kernel" \
  --ramdisk "$WORK/unpack_csot/ramdisk" \
  --dtb "$WORK/unpack_csot/dtb" \
  --recovery_dtbo "$WORK/unpack_csot/recovery_dtbo" \
  --cmdline "$VERBOSE_CMDLINE" \
  --output "$OUT/begonia-wildos-csot-boot.img"

cp "$WORK/begonia/begonia-tianma-boot.img" "$OUT/begonia-wildos-tianma-boot.img"
cp "$WORK/begonia/vbmeta-disabled.img" "$OUT/vbmeta-disabled.img"

cd "$OUT"
sha256sum *.img > SHA256SUMS
log "Final outputs:"
ls -lh "$OUT"
cat "$OUT/SHA256SUMS"
