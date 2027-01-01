#!/bin/sh
# Activate/deactivate mobile internet over MT6785 DPMAIF (ccmni0) and test speed.
# Usage:
#   begonia-data.sh up [apn]
#   begonia-data.sh down
#   begonia-data.sh status
#   begonia-data.sh speedtest
set -eu

CMD="${1:-status}"
APN_ARG="${2:-}"
IFACE="ccmni0"
STATE_FILE="/run/begonia-data.env"

at_exec() {
  python3 - "$1" <<'PY'
import os, select, sys, time
cmds = sys.argv[1].split(";;")
fd = os.open("/dev/ccci_at0", os.O_RDWR | os.O_NONBLOCK)
def rd(t=1.5):
    out = bytearray()
    end = time.monotonic() + t
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], min(0.15, max(0.01, end - time.monotonic())))
        if not r: continue
        try: c = os.read(fd, 4096)
        except BlockingIOError: continue
        if not c: break
        out.extend(c)
        if b"\r\nOK\r\n" in out or b"\r\nERROR\r\n" in out or b"+CME ERROR" in out:
            time.sleep(0.06)
            try:
                while True:
                    c2 = os.read(fd, 4096)
                    if not c2: break
                    out.extend(c2)
            except BlockingIOError: pass
            break
    return out.decode("latin1", "replace")
rd(0.2)
for raw in cmds:
    raw = raw.strip()
    if not raw: continue
    os.write(fd, (raw + "\r\n").encode())
    wt = 8.0 if "CGACT=1" in raw else 2.0
    print(f"=== {raw} ===")
    print(rd(wt).strip())
os.close(fd)
PY
}

pause_mm() {
  systemctl stop ModemManager 2>/dev/null || true
  pkill -f "begonia-modem/mtk_at_mux.py" 2>/dev/null || true
  sleep 0.4
}

resume_mm() {
  nohup python3 -u /usr/local/lib/begonia-modem/mtk_at_mux.py --raw-bridge > /run/begonia-at-mux.log 2>&1 < /dev/null &
  echo $! > /run/begonia-at-mux.pid
  sleep 0.5
  systemctl start ModemManager 2>/dev/null || true
}

case "$CMD" in
  up)
    APN="${APN_ARG:-vmi.velcom.by}"
    echo "[begonia-data] Bringing up PDP on APN=${APN} -> ${IFACE}..."
    pause_mm
    OUT="$(at_exec "AT;;AT+EDALLOW=1;;AT+CGDCONT=1,\"IP\",\"${APN}\";;AT+CGACT=1,1;;AT+CGPADDR=1;;AT+CGCONTRDP=1")"
    resume_mm
    echo "$OUT"
    IP="$(echo "$OUT" | sed -n 's/.*+CGPADDR: 1,"\([0-9.]*\)".*/\1/p' | head -n 1)"
    IFID="$(echo "$OUT" | sed -n 's/.*+EIF:[^,]*, *ifup, *1, *[0-9.]*, *\([0-9]*\).*/\1/p' | head -n 1)"
    DNS1="$(echo "$OUT" | sed -n 's/.*+CGCONTRDP: 1,[^,]*,"[^"]*","[^"]*","[^"]*","\([0-9.]*\)".*/\1/p' | head -n 1)"
    IFID="${IFID:-0}"
    IFACE="ccmni${IFID}"
    if [ -z "$IP" ]; then
      echo "[begonia-data] ERROR: carrier did not assign IPv4"
      exit 1
    fi
    ip link set "$IFACE" mtu 1500 up
    ip addr replace "${IP}/32" dev "$IFACE"
    ip route replace default dev "$IFACE" metric 700
    printf "IFACE=%s\nIP=%s\nDNS1=%s\nAPN=%s\n" "$IFACE" "$IP" "${DNS1:-1.1.1.1}" "$APN" > "$STATE_FILE"
    echo "[begonia-data] UP: ${IFACE} ip=${IP}/32 dns=${DNS1:-none} metric=700"
    ;;
  down)
    pause_mm
    at_exec "AT;;AT+CGACT=0,1" || true
    resume_mm
    for dev in ccmni0 ccmni1; do
      ip addr flush dev "$dev" 2>/dev/null || true
      ip link set "$dev" down 2>/dev/null || true
    done
    rm -f "$STATE_FILE"
    echo "[begonia-data] DOWN"
    ;;
  speedtest)
    if [ -f "$STATE_FILE" ]; then . "$STATE_FILE"; fi
    echo "[begonia-data] Testing ping + download speed strictly via ${IFACE}..."
    ping -I "$IFACE" -c 4 -W 3 1.1.1.1 || true
    curl --interface "$IFACE" --connect-timeout 10 --max-time 25 \
      -o /dev/null -s -w "HTTP=%{http_code} bytes=%{size_download} time=%{time_total}s speed=%{speed_download} B/s\n" \
      "https://speed.cloudflare.com/__down?bytes=5000000" || \
    curl --interface "$IFACE" --connect-timeout 10 --max-time 25 \
      -o /dev/null -s -w "HTTP=%{http_code} bytes=%{size_download} time=%{time_total}s speed=%{speed_download} B/s\n" \
      "http://speedtest.tele2.net/1MB.zip" || true
    ;;
  status|*)
    ip -br addr show ccmni0 ccmni1 2>/dev/null || true
    cat /sys/kernel/debug/mtk_eccci/dpmaif_net_ro 2>/dev/null || true
    ;;
esac
