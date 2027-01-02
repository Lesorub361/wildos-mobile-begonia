#!/bin/sh
# Redmi Note 8 Pro (begonia) MediaTek MT6785 MD1 modem bring-up for mainline Linux 7.4.
# Hardware safety invariant: nvdata/protect1/protect2/nvcfg are mounted strictly
# read-only (ro,noload) with RAM-only tmpfs overlayfs on top (ZERO flash writes).
set -eu

LIB_DIR="/usr/local/lib/begonia-modem"
READY_FILE="/run/begonia-modem.ready"
FSD_PID_FILE="/run/begonia-ccci-fsd.pid"
MUX_PID_FILE="/run/begonia-at-mux.pid"

log() { echo "[begonia-modem] $*"; }

# Keep Wi-Fi responsive when idle (prevents SSH drops during screen sleep)
iw dev wlan0 set power_save off 2>/dev/null || true

# 0. Wait briefly for UFS by-partlabel symlinks on early boot
for _ in $(seq 1 30); do
  [ -e /dev/disk/by-partlabel/nvdata ] && [ -e /dev/disk/by-partlabel/md1img ] && break
  sleep 0.2
done

# 1. Mount NV/protect partitions strictly read-only + tmpfs overlayfs in RAM
mkdir -p /run/begonia-nv/ro/nvdata /run/begonia-nv/ro/protect_f /run/begonia-nv/ro/protect_s /run/begonia-nv/ro/nvcfg
mkdir -p /run/begonia-nv/rw/nvdata/u /run/begonia-nv/rw/nvdata/w
mkdir -p /run/begonia-nv/rw/protect_f/u /run/begonia-nv/rw/protect_f/w
mkdir -p /run/begonia-nv/rw/protect_s/u /run/begonia-nv/rw/protect_s/w
mkdir -p /run/begonia-nv/rw/nvcfg/u /run/begonia-nv/rw/nvcfg/w
mkdir -p /mnt/vendor/nvdata /mnt/vendor/protect_f /mnt/vendor/protect_s /mnt/vendor/nvcfg

mountpoint -q /run/begonia-nv/ro/nvdata    || mount -o ro,noload /dev/disk/by-partlabel/nvdata   /run/begonia-nv/ro/nvdata
mountpoint -q /run/begonia-nv/ro/protect_f || mount -o ro,noload /dev/disk/by-partlabel/protect1 /run/begonia-nv/ro/protect_f
mountpoint -q /run/begonia-nv/ro/protect_s || mount -o ro,noload /dev/disk/by-partlabel/protect2 /run/begonia-nv/ro/protect_s
mountpoint -q /run/begonia-nv/ro/nvcfg     || mount -o ro,noload /dev/disk/by-partlabel/nvcfg    /run/begonia-nv/ro/nvcfg

mountpoint -q /mnt/vendor/nvdata    || mount -t overlay overlay -o lowerdir=/run/begonia-nv/ro/nvdata,upperdir=/run/begonia-nv/rw/nvdata/u,workdir=/run/begonia-nv/rw/nvdata/w /mnt/vendor/nvdata
mountpoint -q /mnt/vendor/protect_f || mount -t overlay overlay -o lowerdir=/run/begonia-nv/ro/protect_f,upperdir=/run/begonia-nv/rw/protect_f/u,workdir=/run/begonia-nv/rw/protect_f/w /mnt/vendor/protect_f
mountpoint -q /mnt/vendor/protect_s || mount -t overlay overlay -o lowerdir=/run/begonia-nv/ro/protect_s,upperdir=/run/begonia-nv/rw/protect_s/u,workdir=/run/begonia-nv/rw/protect_s/w /mnt/vendor/protect_s
mountpoint -q /mnt/vendor/nvcfg     || mount -t overlay overlay -o lowerdir=/run/begonia-nv/ro/nvcfg,upperdir=/run/begonia-nv/rw/nvcfg/u,workdir=/run/begonia-nv/rw/nvcfg/w /mnt/vendor/nvcfg

# Ensure debugfs is mounted for hs3_ready status check
mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug 2>/dev/null || true

# 2. Clean up any stale daemons from a previous run (must close /dev/ccci_fs0 before rmmod!)
for pf in "$MUX_PID_FILE" "$FSD_PID_FILE"; do
  if [ -f "$pf" ]; then
    kill "$(cat "$pf")" 2>/dev/null || true
    rm -f "$pf"
  fi
done
pkill -f "begonia-modem/mtk_at_mux.py" 2>/dev/null || true
pkill -f "begonia-modem/ccci_fsd.py" 2>/dev/null || true
rm -f "$READY_FILE"
sleep 0.2

wait_hs3() {
  for _ in $(seq 1 40); do
    if [ -r /sys/kernel/debug/mtk_eccci/ccism_ro ] && \
       grep -q "hs3_ready: true" /sys/kernel/debug/mtk_eccci/ccism_ro 2>/dev/null; then
      return 0
    fi
    sleep 0.3
  done
  return 1
}

# 3. Release LK warm MD1 power-domain state cleanly via attach+detach BEFORE starting MD1
#    (keeps LK's intact mblock-19 md1rom/md1drdi/md1dsp untouched while resetting MD_BOOT_VECTOR_EN -> 0)
if [ ! -f /run/begonia-md1-coldcycled ]; then
  log "Releasing warm LK MD1 power-domain state..."
  if lsmod | grep -q '^mtk_eccci '; then
    rmmod mtk_eccci || true
  else
    modprobe mtk_eccci parse_on_probe=0 md_pwr_enable=0 md_let_go=0 md_send_hs1=0 || true
    sleep 0.2
    rmmod mtk_eccci || true
  fi
  sleep 0.4
  touch /run/begonia-md1-coldcycled
fi

# 4. Start userspace CCCI NVRAM/FS responder (/dev/ccci_fs0)
log "Starting ccci_fsd.py..."
nohup python3 -u "${LIB_DIR}/ccci_fsd.py" > /run/begonia-ccci-fsd.log 2>&1 < /dev/null &
echo $! > "$FSD_PID_FILE"
sleep 0.2

# 5. Load mtk_eccci (cold-boots MD1 from intact LK mblock-19 with md_load_fw=0)
if ! lsmod | grep -q '^mtk_eccci '; then
  log "Loading mtk_eccci..."
  modprobe mtk_eccci
fi

if ! wait_hs3; then
  log "HS3 not ready on first attempt; retrying clean cold-reload with md_load_fw=1..."
  kill "$(cat "$FSD_PID_FILE" 2>/dev/null)" 2>/dev/null || true
  pkill -f "begonia-modem/ccci_fsd.py" 2>/dev/null || true
  sleep 0.3
  rmmod mtk_eccci || true
  sleep 0.5
  nohup python3 -u "${LIB_DIR}/ccci_fsd.py" > /run/begonia-ccci-fsd.log 2>&1 < /dev/null &
  echo $! > "$FSD_PID_FILE"
  sleep 0.2
  modprobe mtk_eccci md_load_fw=1
  if ! wait_hs3; then
    log "ERROR: MD1 did not reach HS3 BOOT READY!"
    exit 1
  fi
fi
log "MD1 reached HS3 BOOT READY!"

# 5. Load virtual TTY bridge (mtk-at-bridge -> /dev/ttyMTMD0)
if ! lsmod | grep -q '^mtk_at_bridge '; then
  log "Loading mtk-at-bridge..."
  modprobe mtk-at-bridge
fi
for _ in $(seq 1 20); do
  [ -e /dev/mtk-at-bridge0 ] && [ -e /dev/ttyMTMD0 ] && break
  sleep 0.1
done

# 6. Start AT raw bridge with pre-init (AT+ESLP=0, AT+ERAT=6 4G/3G/2G auto, AT+CFUN=1, wait +CPIN:)
log "Starting mtk_at_mux.py --raw-bridge --init --erat 6..."
nohup python3 -u "${LIB_DIR}/mtk_at_mux.py" \
  --raw-bridge --init --erat 6 --ready-file "$READY_FILE" \
  > /run/begonia-at-mux.log 2>&1 < /dev/null &
echo $! > "$MUX_PID_FILE"

for _ in $(seq 1 80); do
  [ -f "$READY_FILE" ] && break
  sleep 0.25
done
if [ ! -f "$READY_FILE" ]; then
  log "WARNING: AT bridge did not signal ready within 20s"
fi

# 7. Notify udev so ModemManager picks up /dev/ttyMTMD0 immediately
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --action=change /dev/ttyMTMD0 /dev/ttyMTMD1 2>/dev/null || true
udevadm settle --timeout=5 2>/dev/null || true
log "Modem ready for ModemManager on /dev/ttyMTMD0"
