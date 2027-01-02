#!/bin/sh
# Activate/deactivate mobile internet over MT6785 DPMAIF (ccmni0), configure DNS, and test speed.
# Uses /run/begonia-at.sock when mtk_at_mux.py is running (ZERO ModemManager interruption!).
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
CTRL_SOCK="/run/begonia-at.sock"

at_exec() {
  if [ -S "$CTRL_SOCK" ]; then
    python3 - "$CTRL_SOCK" "$1" <<'PY'
import socket, sys
sock_path, payload = sys.argv[1], sys.argv[2]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(25.0)
s.connect(sock_path)
s.sendall((payload + "\n").encode("utf-8"))
s.shutdown(socket.SHUT_WR)
out = bytearray()
while True:
    chunk = s.recv(4096)
    if not chunk:
        break
    out.extend(chunk)
s.close()
sys.stdout.write(out.decode("utf-8", "replace"))
PY
    return 0
  fi

  # Fallback if mtk_at_mux control socket is not running
  systemctl stop ModemManager 2>/dev/null || true
  pkill -f "begonia-modem/mtk_at_mux.py" 2>/dev/null || true
  sleep 0.4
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
  nohup python3 -u /usr/local/lib/begonia-modem/mtk_at_mux.py --raw-bridge > /run/begonia-at-mux.log 2>&1 < /dev/null &
  echo $! > /run/begonia-at-mux.pid
  sleep 0.5
  systemctl start ModemManager 2>/dev/null || true
}

detect_apn() {
  if [ -n "$APN_ARG" ]; then
    echo "$APN_ARG"
    return 0
  fi
  # 1. Check if user configured a custom APN in NetworkManager (Wild Settings)
  NM_APN="$(nmcli -t -f TYPE,UUID connection show 2>/dev/null | awk -F: '$1=="gsm"{print $2; exit}' | while read -r u; do
    [ -n "$u" ] && nmcli -g gsm.apn connection show "$u" 2>/dev/null || true
  done)"
  if [ -n "$NM_APN" ]; then
    echo "$NM_APN"
    return 0
  fi
  # 2. Auto-detect by SIM/operator MCC+MNC from ModemManager
  OP_ID="$(mmcli -m any -K 2>/dev/null | awk -F': ' '/modem\.3gpp\.operator-code/{print $2; exit}' | tr -d '[:space:]')"
  if [ -z "$OP_ID" ]; then
    SIM_PATH="$(mmcli -m any -K 2>/dev/null | awk -F': ' '/modem\.generic\.sim /{print $2; exit}' | tr -d '[:space:]')"
    if [ -n "$SIM_PATH" ] && [ "$SIM_PATH" != "--" ]; then
      OP_ID="$(mmcli -i "$SIM_PATH" -K 2>/dev/null | awk -F': ' '/sim\.properties\.operator-code/{print $2; exit}' | tr -d '[:space:]')"
    fi
  fi
  case "$OP_ID" in
    25701) echo "vmi.velcom.by" ;;
    25702) echo "mts" ;;
    25704) echo "internet.life.com.by" ;;
    25001) echo "internet.mts.ru" ;;
    25002) echo "internet" ;;
    25099) echo "internet.beeline.ru" ;;
    25020) echo "internet.tele2.ru" ;;
    25011) echo "internet.yota" ;;
    25501) echo "internet" ;;
    25503) echo "internet" ;;
    25506) echo "internet" ;;
    40101|40102|40177) echo "internet" ;;
    *)     echo "internet" ;;
  esac
}

case "$CMD" in
  up)
    APN="$(detect_apn)"
    echo "[begonia-data] Bringing up PDP on APN=${APN} -> ${IFACE}..."
    OUT="$(at_exec "AT;;AT+EDALLOW=1;;AT+CGDCONT=1,\"IP\",\"${APN}\";;AT+CGACT=1,1;;AT+CGPADDR=1;;AT+CGCONTRDP=1")"
    # If bearer was already active or stale after RAT switch (+CME ERROR: 5847 or missing +EIF),
    # cleanly recycle CID 1 once so MD1 emits a fresh +EIF: <transIntfId>, ifup with exact if_id.
    if echo "$OUT" | grep -qE "CME ERROR: 5847|CME ERROR: 5843" || ! echo "$OUT" | grep -q "+EIF:.*ifup"; then
      echo "[begonia-data] Recycling CID 1 for clean +EIF interface binding..."
      OUT="$(at_exec "AT+CGACT=0,1;;AT+CGDCONT=1,\"IP\",\"${APN}\";;AT+CGACT=1,1;;AT+CGPADDR=1;;AT+CGCONTRDP=1")"
    fi
    echo "$OUT"
    IP="$(echo "$OUT" | sed -n 's/.*+CGPADDR: 1,"\([0-9.]*\)".*/\1/p' | head -n 1)"
    if [ -z "$IP" ]; then
      IP="$(echo "$OUT" | sed -n 's/.*+EIF:[^,]*, *ifup, *[^,]*, *\([0-9.]*\).*/\1/p' | head -n 1)"
    fi
    TID="$(echo "$OUT" | sed -n 's/.*+EIF: *\([0-9][0-9]*\), *ifup.*/\1/p' | head -n 1)"
    DNS1="$(echo "$OUT" | sed -n 's/.*+CGCONTRDP: 1,[^,]*,"[^"]*","[^"]*","[^"]*","\([0-9.]*\)".*/\1/p' | head -n 1)"
    DNS2="$(echo "$OUT" | sed -n 's/.*+CGCONTRDP: 1,[^,]*,"[^"]*","[^"]*","[^"]*","[^"]*","\([0-9.]*\)".*/\1/p' | head -n 1)"
    if [ -n "$TID" ]; then
      IFID=$((TID % 100))
    else
      IFID=0
    fi
    if [ -z "$IP" ]; then
      echo "[begonia-data] ERROR: carrier did not assign IPv4"
      exit 1
    fi
    # Bind ccmni0 dynamically to MD1's allocated DPMAIF channel_id (0..20)
    if [ -w /sys/kernel/debug/mtk_eccci/dpmaif_if_id ]; then
      echo "$IFID" > /sys/kernel/debug/mtk_eccci/dpmaif_if_id
      IFACE="ccmni0"
    elif [ "$IFID" -le 1 ]; then
      IFACE="ccmni${IFID}"
    else
      IFACE="ccmni0"
    fi
    ip link set "$IFACE" mtu 1500 up
    ip -4 addr flush dev "$IFACE" 2>/dev/null || true
    ip addr add "${IP}/32" dev "$IFACE"
    ip route replace default dev "$IFACE" metric 700
    # Configure systemd-resolved DNS on ccmni0 so browsers/apps resolve hostnames with Wi-Fi OFF
    if command -v resolvectl >/dev/null 2>&1; then
      DNS_LIST=""
      [ -n "$DNS1" ] && DNS_LIST="$DNS1"
      [ -n "$DNS2" ] && DNS_LIST="${DNS_LIST:+$DNS_LIST }$DNS2"
      [ -z "$DNS_LIST" ] && DNS_LIST="1.1.1.1 8.8.8.8"
      # shellcheck disable=SC2086
      resolvectl dns "$IFACE" $DNS_LIST 2>/dev/null || true
      resolvectl domain "$IFACE" '~.' 2>/dev/null || true
      resolvectl default-route "$IFACE" true 2>/dev/null || true
    fi
    printf "IFACE=%s\nIFID=%s\nTID=%s\nIP=%s\nDNS1=%s\nDNS2=%s\nAPN=%s\n" \
      "$IFACE" "$IFID" "${TID:-0}" "$IP" "${DNS1:-1.1.1.1}" "${DNS2:-8.8.8.8}" "$APN" > "$STATE_FILE"
    echo "[begonia-data] UP: ${IFACE} (if_id=${IFID}, tid=${TID:-0}) ip=${IP}/32 dns=${DNS1:-1.1.1.1} ${DNS2:-} apn=${APN} metric=700"
    ;;
  down)
    at_exec "AT;;AT+CGACT=0,1" >/dev/null 2>&1 || true
    for dev in ccmni0 ccmni1; do
      if command -v resolvectl >/dev/null 2>&1; then
        resolvectl revert "$dev" 2>/dev/null || true
      fi
      ip route del default dev "$dev" 2>/dev/null || true
      ip addr flush dev "$dev" 2>/dev/null || true
      ip link set "$dev" down 2>/dev/null || true
    done
    rm -f "$STATE_FILE"
    echo "[begonia-data] DOWN"
    ;;
  speedtest)
    if [ -f "$STATE_FILE" ]; then . "$STATE_FILE"; fi
    echo "[begonia-data] Testing ping + DNS + download speed strictly via ${IFACE}..."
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
    resolvectl status "$IFACE" 2>/dev/null | head -n 10 || true
    cat /sys/kernel/debug/mtk_eccci/dpmaif_net_ro 2>/dev/null || true
    ;;
esac
