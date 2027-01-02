#!/usr/bin/env bash
set -euo pipefail

WORK="${PWD}/work"
OUT="${PWD}/out"
mkdir -p "$WORK" "$OUT"

BEGONIA_VER="v0.2.1"
BEGONIA_BASE="https://github.com/eyesblue/begonia-linux/releases/download/${BEGONIA_VER}"

WILDOS_TAG="v2026.12.19.1147"
WILDOS_ZIP="wildos-oneplus-fajita-2026.12.19.1147.zip"
WILDOS_URL="https://github.com/wildorigins/wildos-mobile/releases/download/${WILDOS_TAG}/${WILDOS_ZIP}"

log() { echo "===> $*"; }

log "Checking system tools"
for tool in \
  git curl unzip file simg2img img2simg fsck.erofs mkfs.ext4 e2fsck \
  sfdisk fdisk losetup partprobe lsblk mount mountpoint sudo python3 \
  openssl sha256sum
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
libcomposite
btmtk_wmt
EOF

# Prevent ANY unit from hanging boot forever (like droid-juicer.service "no limit")
log "Setting strict systemd timeouts (DefaultTimeoutStartSec=15s)"
mkdir -p "$ROOTFS/etc/systemd/system.conf.d"
cat > "$ROOTFS/etc/systemd/system.conf.d/99-begonia.conf" <<'EOF'
[Manager]
DefaultTimeoutStartSec=15s
DefaultTimeoutStopSec=10s
DefaultDeviceTimeoutSec=15s
EOF

# Hard-mask Pixel/Qualcomm/OnePlus/verity/A-B/firewall/plymouth/USB-link services
log "Hard-masking incompatible services via /dev/null"
MASK_EXPLICIT=(
  droid-juicer.service
  wildos-usb-bridge.service
  wildos-link-usb.service
  umtp-responder.service
  wildos-firewall.service
  wildos-vpn-lockdown.service
  wildos-vpn-lockdown-apply.path
  wildos-fp-fajita.timer
  wild-oops-restart.service
  q6voiced.service
  qrtr-ns.service
  wildos-ab-mark.service
  wildos-update.service
  wildos-verity.service
  pixel-firmware.service
  google-oriole-firmware.service
  fajita-sensor-files.service
  fajita-modem-files.service
  hexagonrpcd.service
  qbootctl.service
  rmtfs.service
  tqftpserv.service
  pd-mapper.service
  systemd-cryptsetup@userdata.service
  nftables.service
  ufw.service
  firewalld.service
  plymouth-start.service
  plymouth-quit.service
  plymouth-quit-wait.service
  plymouth-read-write.service
  plymouth-switch-root.service
)
MASK_RE='^(droid-juicer|hexagon|qbootctl|rmtfs|tqftpserv|pd-mapper|q6voiced|qrtr-ns|fajita|oriole|pixel|gs101|qcom|wildos-usb-bridge|wildos-link-usb|wildos-firewall|wildos-vpn-lockdown|wildos-fp-fajita|wild-oops-restart|wildos-ab-mark|wildos-update|wildos-verity|systemd-cryptsetup@userdata|plymouth|nftables|ufw|firewalld).*\.(service|socket|target|timer|path)$'

mkdir -p "$ROOTFS/etc/systemd/system"
for svc in "${MASK_EXPLICIT[@]}"; do
  rm -f "$ROOTFS/etc/systemd/system"/*.wants/"$svc" 2>/dev/null || true
  ln -sf /dev/null "$ROOTFS/etc/systemd/system/$svc"
done

# Auto-scan all unit directories and mask any remaining matching Qualcomm/Pixel/fajita units
for dir in "$ROOTFS/usr/lib/systemd/system" "$ROOTFS/lib/systemd/system" "$ROOTFS/etc/systemd/system"; do
  [ -d "$dir" ] || continue
  while IFS= read -r -d '' unit_path; do
    unit="$(basename "$unit_path")"
    if [[ "$unit" =~ $MASK_RE ]]; then
      rm -f "$ROOTFS/etc/systemd/system"/*.wants/"$unit" 2>/dev/null || true
      ln -sf /dev/null "$ROOTFS/etc/systemd/system/$unit"
    fi
  done < <(find "$dir" -maxdepth 1 \( -type f -o -type l \) -print0)
done

# Clean up any old wildos-link-usb drop-in so nothing references it
rm -rf "$ROOTFS/etc/systemd/system/wildos-link-usb.service.d"

# Install mediatek-wifi helper script and enable service
if [ -f scripts/mediatek-wifi ]; then
  install -D -m 0755 scripts/mediatek-wifi "$ROOTFS/usr/libexec/mediatek-wifi"
fi
if [ -f "$ROOTFS/usr/lib/systemd/system/mediatek-wifi.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf /usr/lib/systemd/system/mediatek-wifi.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/mediatek-wifi.service"
fi

# Install openssh-server inside arm64 rootfs if missing
if [ ! -x "$ROOTFS/usr/sbin/sshd" ] && [ ! -x "$ROOTFS/sbin/sshd" ]; then
  log "sshd not found in Wild OS rootfs — installing openssh-server via qemu binfmt chroot"
  mount --bind /dev "$ROOTFS/dev"
  mount --bind /dev/pts "$ROOTFS/dev/pts"
  mount -t proc proc "$ROOTFS/proc"
  mount -t sysfs sysfs "$ROOTFS/sys"
  ORIG_RESOLV_LINK=""
  if [ -L "$ROOTFS/etc/resolv.conf" ]; then
    ORIG_RESOLV_LINK="$(readlink "$ROOTFS/etc/resolv.conf")"
  fi
  rm -f "$ROOTFS/etc/resolv.conf"
  cp -L /etc/resolv.conf "$ROOTFS/etc/resolv.conf" || printf "nameserver 1.1.1.1\nnameserver 8.8.8.8\n" > "$ROOTFS/etc/resolv.conf"
  QEMU_BIN=""
  for qb in /usr/bin/qemu-aarch64-static /usr/bin/qemu-aarch64; do
    if [ -x "$qb" ]; then
      QEMU_BIN="$qb"
      break
    fi
  done
  if [ -n "$QEMU_BIN" ]; then
    cp "$QEMU_BIN" "$ROOTFS/usr/bin/qemu-aarch64-static" || true
  fi
  chroot "$ROOTFS" /bin/sh -c 'DEBIAN_FRONTEND=noninteractive apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends openssh-server foot epiphany-browser flatpak gnome-software gnome-software-plugin-flatpak librsvg2-common desktop-file-utils xdg-desktop-portal-gtk curl iputils-ping htop && apt-get clean && rm -rf /var/lib/apt/lists/*'
  chroot "$ROOTFS" /bin/sh -c 'flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true'
  rm -f "$ROOTFS/usr/bin/qemu-aarch64-static"
  if [ -n "$ORIG_RESOLV_LINK" ]; then
    rm -f "$ROOTFS/etc/resolv.conf"
    ln -sf "$ORIG_RESOLV_LINK" "$ROOTFS/etc/resolv.conf"
  fi
  umount "$ROOTFS/sys" "$ROOTFS/proc" "$ROOTFS/dev/pts" "$ROOTFS/dev" || true
fi

# Enable SSH (root / 00000000) and verify sshd binary exists
log "Configuring SSH (root / 00000000) and tty1 getty"
rm -f "$ROOTFS/etc/systemd/system/ssh.service" "$ROOTFS/etc/systemd/system/sshd.service" 2>/dev/null || true
SSH_UNIT=""
for cand in \
  "$ROOTFS/usr/lib/systemd/system/ssh.service" \
  "$ROOTFS/lib/systemd/system/ssh.service" \
  "$ROOTFS/usr/lib/systemd/system/sshd.service" \
  "$ROOTFS/lib/systemd/system/sshd.service"
do
  if [ -f "$cand" ] || [ -L "$cand" ]; then
    SSH_UNIT="$cand"
    break
  fi
done
if [ -n "$SSH_UNIT" ]; then
  SSH_NAME="$(basename "$SSH_UNIT")"
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf "/usr/lib/systemd/system/$SSH_NAME" "$ROOTFS/etc/systemd/system/multi-user.target.wants/$SSH_NAME"
  log "Enabled SSH unit: $SSH_NAME"
else
  log "WARNING: No ssh.service/sshd.service unit found in rootfs!"
fi
if [ -x "$ROOTFS/usr/sbin/sshd" ] || [ -x "$ROOTFS/sbin/sshd" ]; then
  log "Verified sshd binary present"
else
  log "WARNING: sshd binary NOT found in rootfs!"
fi
if [ -d "$ROOTFS/etc/ssh" ]; then
  mkdir -p "$ROOTFS/etc/ssh/sshd_config.d"
  cat > "$ROOTFS/etc/ssh/sshd_config.d/99-begonia-debug.conf" <<'EOF'
PermitRootLogin yes
PasswordAuthentication yes
EOF
fi
if [ -f "$ROOTFS/etc/shadow" ]; then
  ROOT_HASH="$(openssl passwd -6 00000000)"
  sed -i "s|^root:[^:]*:|root:${ROOT_HASH}:|" "$ROOTFS/etc/shadow" || true
  WILD_HASH="$(openssl passwd -6 0000)"
  sed -i "s|^wild:[^:]*:|wild:${WILD_HASH}:|" "$ROOTFS/etc/shadow" || true
  chown root:shadow "$ROOTFS/etc/shadow" 2>/dev/null || true
  chmod 0640 "$ROOTFS/etc/shadow" 2>/dev/null || true
fi
if [ -f "$ROOTFS/etc/gshadow" ]; then
  chown root:shadow "$ROOTFS/etc/gshadow" 2>/dev/null || true
  chmod 0640 "$ROOTFS/etc/gshadow" 2>/dev/null || true
fi

# Ensure tty1 getty is UNMASKED and available as fallback console
rm -f "$ROOTFS/etc/systemd/system/getty@tty1.service" 2>/dev/null || true
if [ -f "$ROOTFS/usr/lib/systemd/system/getty@.service" ]; then
  mkdir -p "$ROOTFS/etc/systemd/system/getty.target.wants"
  ln -sf /usr/lib/systemd/system/getty@.service "$ROOTFS/etc/systemd/system/getty.target.wants/getty@tty1.service"
fi

# Audit: print masked units and remaining enabled services in build log
log "AUDIT: Masked units in /etc/systemd/system:"
find "$ROOTFS/etc/systemd/system" -maxdepth 1 -type l -lname /dev/null -printf "  MASKED: %f\n" | sort || true
log "AUDIT: Remaining enabled units in *.wants:"
for w in "$ROOTFS/etc/systemd/system"/*.wants; do
  [ -d "$w" ] || continue
  echo "  [$(basename "$w")]"
  ls -1 "$w" | sed 's/^/    - /'
done

# Ensure /home/wild belongs to uid/gid 1000 (wild:wild) so greetd/wild-shell can write config/cache
if [ -d "$ROOTFS/home/wild" ]; then
  log "Fixing /home/wild ownership (1000:1000)"
  chown -R 1000:1000 "$ROOTFS/home/wild"
  chmod 755 "$ROOTFS/home/wild"
fi

# Install MediaTek MT6785 MD1 cellular modem stack (mtk_eccci + mtk-at-bridge + ModemManager)
if [ -d drivers/mtk-eccci/systemd ]; then
  log "Installing begonia MD1 cellular modem stack"
  KVER_MOD="$(ls -1 "$ROOTFS/usr/lib/modules" 2>/dev/null | head -n 1 || true)"
  if [ -n "$KVER_MOD" ] && [ -f drivers/mtk-eccci/mtk_eccci.ko ] && [ -f drivers/mtk-eccci/omnipha/mtk-at-bridge.ko ]; then
    install -D -m 0644 drivers/mtk-eccci/mtk_eccci.ko "$ROOTFS/usr/lib/modules/${KVER_MOD}/extra/mtk_eccci.ko"
    install -D -m 0644 drivers/mtk-eccci/omnipha/mtk-at-bridge.ko "$ROOTFS/usr/lib/modules/${KVER_MOD}/extra/mtk-at-bridge.ko"
    if [ -f drivers/mtk-eccci/audio/mt6785-mt6359.ko ]; then
      install -D -m 0644 drivers/mtk-eccci/audio/mt6785-mt6359.ko "$ROOTFS/usr/lib/modules/${KVER_MOD}/updates/mt6785-mt6359.ko"
      log "Installed mt6785-mt6359.ko (with MD1 PCM 2 speech BE) into updates/"
    fi
    if command -v depmod >/dev/null 2>&1; then
      depmod -b "$ROOTFS" "$KVER_MOD" || true
    fi
    log "Installed mtk_eccci.ko & mtk-at-bridge.ko for kernel ${KVER_MOD}"
  else
    log "WARNING: prebuilt mtk_eccci.ko/mtk-at-bridge.ko not found; skipping .ko install"
  fi
  # Install UCM2 Voice Call profile (Earpiece / Speaker / Headphones / Mic1 / Headset for callaudiod)
  if [ -f drivers/mtk-eccci/audio/ucm2/VoiceCall.conf ]; then
    install -D -m 0644 drivers/mtk-eccci/audio/ucm2/mt6785-begonia.conf "$ROOTFS/usr/share/alsa/ucm2/MediaTek/mt6785-begonia/mt6785-begonia.conf"
    install -D -m 0644 drivers/mtk-eccci/audio/ucm2/VoiceCall.conf "$ROOTFS/usr/share/alsa/ucm2/MediaTek/mt6785-begonia/VoiceCall.conf"
    log "Installed ALSA UCM2 Voice Call profile for MT6785 begonia"
  fi
  install -D -m 0755 drivers/mtk-eccci/tools/ccci_fsd.py "$ROOTFS/usr/local/lib/begonia-modem/ccci_fsd.py"
  install -D -m 0755 drivers/mtk-eccci/tools/mtk_at_mux.py "$ROOTFS/usr/local/lib/begonia-modem/mtk_at_mux.py"
  install -D -m 0755 drivers/mtk-eccci/tools/begonia-data-daemon.py "$ROOTFS/usr/local/lib/begonia-modem/begonia-data-daemon.py"
  install -D -m 0755 drivers/mtk-eccci/tools/begonia-speechd.py "$ROOTFS/usr/local/lib/begonia-modem/begonia-speechd.py"
  install -D -m 0755 drivers/mtk-eccci/tools/begonia-data.sh "$ROOTFS/usr/local/bin/begonia-data.sh"
  install -D -m 0755 drivers/mtk-eccci/systemd/begonia-modem-start.sh "$ROOTFS/usr/local/bin/begonia-modem-start.sh"
  install -D -m 0755 drivers/mtk-eccci/systemd/begonia-modem-stop.sh "$ROOTFS/usr/local/bin/begonia-modem-stop.sh"
  install -D -m 0644 drivers/mtk-eccci/systemd/77-mm-mtk-begonia.rules "$ROOTFS/etc/udev/rules.d/77-mm-mtk-begonia.rules"
  install -D -m 0644 drivers/mtk-eccci/systemd/50-begonia-modemmanager.rules "$ROOTFS/etc/polkit-1/rules.d/50-begonia-modemmanager.rules"
  install -D -m 0644 drivers/mtk-eccci/systemd/mtk-eccci.conf "$ROOTFS/etc/modprobe.d/mtk-eccci.conf"
  install -D -m 0644 drivers/mtk-eccci/systemd/begonia-modem.service "$ROOTFS/etc/systemd/system/begonia-modem.service"
  install -D -m 0644 drivers/mtk-eccci/systemd/begonia-data.service "$ROOTFS/etc/systemd/system/begonia-data.service"
  install -D -m 0644 drivers/mtk-eccci/systemd/begonia-speech.service "$ROOTFS/etc/systemd/system/begonia-speech.service"
  install -D -m 0644 drivers/mtk-eccci/systemd/10-begonia-modem.conf "$ROOTFS/etc/systemd/system/ModemManager.service.d/10-begonia-modem.conf"
  mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
  ln -sf /etc/systemd/system/begonia-modem.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/begonia-modem.service"
  ln -sf /etc/systemd/system/begonia-data.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/begonia-data.service"
  ln -sf /etc/systemd/system/begonia-speech.service \
    "$ROOTFS/etc/systemd/system/multi-user.target.wants/begonia-speech.service"
  if [ -f "$ROOTFS/usr/lib/systemd/system/ModemManager.service" ]; then
    ln -sf /usr/lib/systemd/system/ModemManager.service \
      "$ROOTFS/etc/systemd/system/multi-user.target.wants/ModemManager.service"
    ln -sf /usr/lib/systemd/system/ModemManager.service \
      "$ROOTFS/etc/systemd/system/dbus-org.freedesktop.ModemManager1.service"
  fi
fi

# Install begonia split-Y touchscreen fix (right half x >= 565 reports y = 2339 - y)
log "Installing begonia-touch-fix service"
install -D -m 0755 scripts/begonia-touch-fix.py "$ROOTFS/usr/local/bin/begonia-touch-fix.py"
install -D -m 0644 scripts/begonia-touch-fix.service "$ROOTFS/etc/systemd/system/begonia-touch-fix.service"
mkdir -p "$ROOTFS/etc/systemd/system/multi-user.target.wants"
ln -sf /etc/systemd/system/begonia-touch-fix.service \
  "$ROOTFS/etc/systemd/system/multi-user.target.wants/begonia-touch-fix.service"

# Install native /usr/bin/wild-update OTA backend for Settings -> Updates
log "Installing wild-update OTA backend for Settings"
install -D -m 0755 scripts/wild-update "$ROOTFS/usr/bin/wild-update"
echo "wild ALL=(root) NOPASSWD: /usr/bin/wild-update" > "$ROOTFS/etc/sudoers.d/wild-update"
chmod 0440 "$ROOTFS/etc/sudoers.d/wild-update"

# Install 1-tap OTA updater (pull fixes & ota-debs directly from GitHub without reflashing)
log "Installing begonia-update OTA tool"
install -D -m 0755 scripts/begonia-update "$ROOTFS/usr/local/bin/begonia-update"
install -D -m 0644 scripts/begonia-update.desktop "$ROOTFS/usr/share/applications/begonia-update.desktop"
mkdir -p "$ROOTFS/etc/sudoers.d"
echo "wild ALL=(root) NOPASSWD: /usr/local/bin/begonia-update" > "$ROOTFS/etc/sudoers.d/begonia-update"
chmod 0440 "$ROOTFS/etc/sudoers.d/begonia-update"

# Silence kernel audit/console spam on tty1
mkdir -p "$ROOTFS/etc/sysctl.d"
echo "kernel.printk = 1 4 1 3" > "$ROOTFS/etc/sysctl.d/99-begonia-quiet.conf"

# Install mobile system monitor (foot + htop sized for 360x780) & hide duplicate foot entries
cat > "$ROOTFS/usr/local/bin/begonia-monitor" <<'MONEOF'
#!/bin/sh
exec foot --app-id=begonia-monitor --override=main.font=monospace:size=8 --override=main.pad=6x44 htop
MONEOF
chmod 755 "$ROOTFS/usr/local/bin/begonia-monitor"
if [ -d "$ROOTFS/home/wild" ]; then
  mkdir -p "$ROOTFS/home/wild/.local/share/applications"
  cat > "$ROOTFS/home/wild/.local/share/applications/htop.desktop" <<'DESKEOF'
[Desktop Entry]
Type=Application
Name=Монитор системы
Comment=CPU, RAM и процессы (компактный)
Exec=/usr/local/bin/begonia-monitor
Icon=htop
Terminal=false
Categories=System;Monitor;
DESKEOF
  for a in footclient foot-server; do
    if [ -f "$ROOTFS/usr/share/applications/${a}.desktop" ]; then
      cp "$ROOTFS/usr/share/applications/${a}.desktop" "$ROOTFS/home/wild/.local/share/applications/${a}.desktop"
      grep -q "^NoDisplay=" "$ROOTFS/home/wild/.local/share/applications/${a}.desktop" && \
        sed -i "s/^NoDisplay=.*/NoDisplay=true/" "$ROOTFS/home/wild/.local/share/applications/${a}.desktop" || \
        echo "NoDisplay=true" >> "$ROOTFS/home/wild/.local/share/applications/${a}.desktop"
    fi
  done
  chown -R 1000:1000 "$ROOTFS/home/wild/.local"
fi

# Configure default Russian locale (avoid circular symlink between /etc/locale.conf and /etc/default/locale)
rm -f "$ROOTFS/etc/default/locale" "$ROOTFS/etc/locale.conf"
cat > "$ROOTFS/etc/locale.conf" <<'LOCEOF'
LANG=ru_RU.UTF-8
LANGUAGE=ru_RU:ru
LC_ALL=ru_RU.UTF-8
LOCEOF
ln -sf /etc/locale.conf "$ROOTFS/etc/default/locale"

# Stamp accurate Begonia GitHub Release version into /etc/os-release
if [ -f "$ROOTFS/etc/os-release" ]; then
  BEG_SHORT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo dev)"
  BEG_VER="v0.1.0-alpha-${GITHUB_RUN_NUMBER:-local}"
  sed -i \
    -e "s/^IMAGE_ID=.*/IMAGE_ID=wildos-mobile-begonia/" \
    -e "s/^VERSION=.*/VERSION=\"${BEG_VER} (Begonia)\"/" \
    -e "s/^PRETTY_NAME=.*/PRETTY_NAME=\"Wild OS Mobile ${BEG_VER} (Redmi Note 8 Pro)\"/" \
    -e "s/^IMAGE_VERSION=.*/IMAGE_VERSION=${BEG_VER}/" \
    "$ROOTFS/etc/os-release"
  grep -q '^BEGONIA_VERSION=' "$ROOTFS/etc/os-release" || echo "BEGONIA_VERSION=\"${BEG_VER}\"" >> "$ROOTFS/etc/os-release"
  grep -q '^BEGONIA_BUILD_ID=' "$ROOTFS/etc/os-release" || echo "BEGONIA_BUILD_ID=\"${BEG_VER} (${BEG_SHORT_SHA})\"" >> "$ROOTFS/etc/os-release"
fi

# Configure foot terminal padding and safe GTK4 headerbar top inset for the notch
if [ -d "$ROOTFS/home/wild" ]; then
  mkdir -p "$ROOTFS/home/wild/.config/foot" "$ROOTFS/home/wild/.config/gtk-4.0"
  cat > "$ROOTFS/home/wild/.config/foot/foot.ini" <<'FOOTEOF'
[main]
font=monospace:size=10
pad=10x44
FOOTEOF
  cat > "$ROOTFS/home/wild/.config/gtk-4.0/gtk.css" <<'CSSEOF'
headerbar,
.titlebar {
    padding-top: 34px;
    min-height: 78px;
}
CSSEOF
  chown -R 1000:1000 "$ROOTFS/home/wild/.config"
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

# Repack CSOT & Tianma boot.img with patched DTB (mtk-eccci@10209000 + no-map mblock-18..21)
# and verbose cmdline (keeping original kernel, ramdisk, and recovery_dtbo intact).
repack_boot_with_eccci_dtb() {
  local IN_BOOT="$1"
  local OUT_BOOT="$2"
  local TMP_DIR="$3"
  rm -rf "$TMP_DIR"
  mkdir -p "$TMP_DIR"
  python3 "$WORK/mkbootimg/unpack_bootimg.py" \
    --boot_img "$IN_BOOT" \
    --out "$TMP_DIR" > "$TMP_DIR/info.txt"

  local DTB_USE="$TMP_DIR/dtb"
  if [ -f drivers/mtk-eccci/tools/patch-begonia-dtb.py ] && command -v dtc >/dev/null 2>&1; then
    python3 drivers/mtk-eccci/tools/patch-begonia-dtb.py "$TMP_DIR/dtb" "$TMP_DIR/dtb.patched"
    DTB_USE="$TMP_DIR/dtb.patched"
    log "Patched DTB with mtk-eccci@10209000 for $(basename "$OUT_BOOT")"
  else
    log "WARNING: dtc or patch-begonia-dtb.py missing; keeping unpatched DTB"
  fi

  local VERBOSE_CMDLINE="bootopt=64S3,32N2,64N2 fbcon=font:TER16x32 consoleblank=0 mem_sleep_default=s2idle loglevel=7 systemd.show_status=1 pmos_boot_uuid=030944d3-5323-486a-9593-f3c894b592a7 pmos_root_uuid=33326f8b-39f7-4b66-9474-c7da21dc1297 pmos_rootfsopts=defaults"
  python3 "$WORK/mkbootimg/mkbootimg.py" \
    --header_version 2 \
    --base 0x40078000 \
    --kernel_offset 0x00008000 \
    --ramdisk_offset 0x07c08000 \
    --second_offset 0xbff88000 \
    --tags_offset 0x0bc08000 \
    --dtb_offset 0x0bc08000 \
    --pagesize 2048 \
    --kernel "$TMP_DIR/kernel" \
    --ramdisk "$TMP_DIR/ramdisk" \
    --dtb "$DTB_USE" \
    --recovery_dtbo "$TMP_DIR/recovery_dtbo" \
    --cmdline "$VERBOSE_CMDLINE" \
    --output "$OUT_BOOT"
}

log "Repacking begonia CSOT & Tianma boot.img with mtk-eccci DTB + verbose cmdline"
repack_boot_with_eccci_dtb "$WORK/begonia/begonia-csot-boot.img" "$OUT/begonia-wildos-csot-boot.img" "$WORK/unpack_csot"
repack_boot_with_eccci_dtb "$WORK/begonia/begonia-tianma-boot.img" "$OUT/begonia-wildos-tianma-boot.img" "$WORK/unpack_tianma"
cp "$WORK/begonia/vbmeta-disabled.img" "$OUT/vbmeta-disabled.img"

cd "$OUT"
sha256sum *.img > SHA256SUMS
log "Final outputs:"
ls -lh "$OUT"
cat "$OUT/SHA256SUMS"
