#!/usr/bin/env python3
"""
GSM 07.10 (3GPP TS 27.010) Basic-Mode CMUX + AT bridge for MediaTek MT6785 /dev/ccci_at0.

Modes:
  --probe [--pin 1111]  : Probes /dev/ccci_at0 (both raw AT and CMUX DLCI 0/1/2),
                          queries modem ID / SIM status / signal / network registration.
  --bridge              : Opens CMUX DLCI 0, DLCI 1, DLCI 2 on /dev/ccci_at0 and bridges
                          DLCI 1 <-> /dev/mtk-at-bridge0 (/dev/ttyMTMD0) and
                          DLCI 2 <-> /dev/mtk-at-bridge1 (/dev/ttyMTMD1) for ModemManager.
"""

import argparse
import os
import re
import select
import socket
import sys
import time

FLAG = 0xF9
CTRL_SABM = 0x2F
CTRL_UA = 0x63
CTRL_DM = 0x0F
CTRL_DISC = 0x43
CTRL_UIH = 0xEF
CTRL_PF = 0x10

# Standard 3GPP TS 27.010 FCS table (poly 0xE0 reversed)
def _make_crc_table():
    tbl = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c >> 1) ^ 0xE0) if (c & 1) else (c >> 1)
        tbl.append(c)
    return tbl

CRC_TABLE = _make_crc_table()


def fcs_calc(data: bytes) -> int:
    fcs = 0xFF
    for b in data:
        fcs = CRC_TABLE[fcs ^ b]
    return 0xFF - fcs


def build_frame(dlci: int, ctrl: int, info: bytes = b"", cr: int = 1) -> bytes:
    addr = ((dlci & 0x3F) << 2) | ((cr & 1) << 1) | 0x01
    n = len(info)
    if n < 128:
        len_bytes = bytes([(n << 1) | 0x01])
    else:
        len_bytes = bytes([(n & 0x7F) << 1, (n >> 7) & 0xFF])
    hdr = bytes([addr, ctrl]) + len_bytes
    # For UIH frames, FCS is computed ONLY over header (addr+ctrl+len)
    fcs = fcs_calc(hdr)
    return bytes([FLAG]) + hdr + info + bytes([fcs, FLAG])


class CmuxParser:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes):
        self.buf.extend(data)
        frames = []
        while True:
            start = self.buf.find(FLAG)
            if start < 0:
                self.buf.clear()
                break
            if start > 0:
                del self.buf[:start]
            # Collapse repeated leading flags
            while len(self.buf) >= 2 and self.buf[1] == FLAG:
                del self.buf[0]
            if len(self.buf) < 6:
                break
            addr = self.buf[1]
            ctrl = self.buf[2]
            l0 = self.buf[3]
            if l0 & 0x01:
                info_len = l0 >> 1
                hdr_len = 3
            else:
                if len(self.buf) < 7:
                    break
                info_len = (l0 >> 1) | (self.buf[4] << 7)
                hdr_len = 4
            total = 1 + hdr_len + info_len + 2  # FLAG + hdr + info + FCS + FLAG
            if len(self.buf) < total:
                break
            if self.buf[total - 1] != FLAG:
                # Resync past broken flag
                del self.buf[0]
                continue
            hdr = bytes(self.buf[1 : 1 + hdr_len])
            info = bytes(self.buf[1 + hdr_len : 1 + hdr_len + info_len])
            fcs_rx = self.buf[1 + hdr_len + info_len]
            del self.buf[:total]
            dlci = (addr >> 2) & 0x3F
            fcs_ok = (fcs_calc(hdr) == fcs_rx)
            frames.append((dlci, ctrl, info, fcs_ok))
        return frames


def drain_read(fd: int, timeout: float = 0.5) -> bytes:
    out = bytearray()
    end = time.monotonic() + timeout
    while True:
        rem = end - time.monotonic()
        if rem <= 0:
            break
        r, _, _ = select.select([fd], [], [], min(rem, 0.1))
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            continue
        if not chunk:
            break
        out.extend(chunk)
    return bytes(out)


def run_probe(dev_path: str, pin: str):
    fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
    print(f"[probe] opened {dev_path} fd={fd}", flush=True)

    # Drain any unsolicited startup bytes
    init_rx = drain_read(fd, 0.5)
    if init_rx:
        print(f"[probe] initial RX ({len(init_rx)}B): {init_rx!r} hex={init_rx[:64].hex()}", flush=True)

    # 1. Try raw AT first
    print("[probe] sending raw AT...", flush=True)
    os.write(fd, b"AT\r\n")
    raw_rx = drain_read(fd, 0.8)
    if raw_rx:
        print(f"[probe] raw AT RX ({len(raw_rx)}B): {raw_rx!r}", flush=True)
    else:
        print("[probe] raw AT: no response (expected if modem starts in CMUX mode)", flush=True)

    # 2. Try raw AT+CMUX=0 if raw AT answered, else send CMUX SABM on DLCI 0 directly
    parser = CmuxParser()
    if raw_rx and b"OK" in raw_rx:
        print("[probe] Modem speaks raw AT directly!", flush=True)
        cmds = ["ATE0", "ATI", "AT+CGMR", "AT+CGSN", "AT+CPIN?"]
        if pin:
            cmds += [f'AT+CPIN="{pin}"', "AT+CPIN?"]
        cmds += ["AT+CFUN?", "AT+CFUN=1", "AT+CSQ", "AT+CREG?", "AT+COPS?"]
        for cmd in cmds:
            os.write(fd, (cmd + "\r\n").encode())
            rx = drain_read(fd, 1.5 if "CPIN=" in cmd or "CFUN=" in cmd else 0.8)
            print(f"  >> {cmd}\n  << {rx.decode('latin1', 'replace').strip()}", flush=True)
        os.close(fd)
        return

    print("[probe] sending GSM 07.10 CMUX SABM on DLCI 0...", flush=True)
    os.write(fd, build_frame(0, CTRL_SABM | CTRL_PF))
    rx = drain_read(fd, 1.0)
    print(f"[probe] DLCI 0 RX ({len(rx)}B): hex={rx.hex()}", flush=True)
    frames = parser.feed(rx)
    for dlci, ctrl, info, ok in frames:
        print(f"  frame dlci={dlci} ctrl=0x{ctrl:02x} fcs_ok={ok} info={info!r}", flush=True)

    # Open DLCI 1 (primary AT) & DLCI 2 (secondary AT)
    for d in (1, 2):
        print(f"[probe] sending SABM on DLCI {d}...", flush=True)
        os.write(fd, build_frame(d, CTRL_SABM | CTRL_PF))
        rx = drain_read(fd, 0.8)
        for dlci, ctrl, info, ok in parser.feed(rx):
            print(f"  frame dlci={dlci} ctrl=0x{ctrl:02x} fcs_ok={ok} info={info!r}", flush=True)

    def send_at_dlci(dlci: int, cmd: str, wait: float = 1.0):
        os.write(fd, build_frame(dlci, CTRL_UIH, (cmd + "\r\n").encode()))
        rx_b = drain_read(fd, wait)
        out = bytearray()
        for f_d, f_c, f_i, f_ok in parser.feed(rx_b):
            if (f_c & ~CTRL_PF) == CTRL_UIH:
                out.extend(f_i)
            else:
                print(f"  [ctrl dlci={f_d} 0x{f_c:02x}] {f_i.hex()}", flush=True)
        print(f"  [DLCI {dlci}] >> {cmd}\n  [DLCI {dlci}] << {out.decode('latin1', 'replace').strip()}", flush=True)
        return bytes(out)

    send_at_dlci(1, "AT", 0.8)
    send_at_dlci(1, "ATE0", 0.8)
    send_at_dlci(1, "ATI", 0.8)
    send_at_dlci(1, "AT+CGSN", 0.8)
    cpin = send_at_dlci(1, "AT+CPIN?", 1.0)
    if pin and b"SIM PIN" in cpin:
        send_at_dlci(1, f'AT+CPIN="{pin}"', 2.0)
        send_at_dlci(1, "AT+CPIN?", 1.0)
    send_at_dlci(1, "AT+CFUN?", 0.8)
    send_at_dlci(1, "AT+CFUN=1", 2.0)
    send_at_dlci(1, "AT+CSQ", 1.0)
    send_at_dlci(1, "AT+CREG?", 1.0)
    send_at_dlci(1, "AT+COPS?", 1.5)
    os.close(fd)


def run_bridge(dev_path: str, bridges):
    at_fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
    parser = CmuxParser()
    # Open CMUX control DLCI 0 + one DLCI per bridge
    os.write(at_fd, build_frame(0, CTRL_SABM | CTRL_PF))
    time.sleep(0.2)
    dlci_to_fd = {}
    fd_to_dlci = {}
    for idx, bpath in enumerate(bridges):
        dlci = idx + 1
        os.write(at_fd, build_frame(dlci, CTRL_SABM | CTRL_PF))
        time.sleep(0.1)
        bfd = os.open(bpath, os.O_RDWR | os.O_NONBLOCK)
        dlci_to_fd[dlci] = bfd
        fd_to_dlci[bfd] = dlci
        print(f"[bridge] DLCI {dlci} <-> {bpath} (fd={bfd})", flush=True)

    raw_mode = False
    # Check if DLCI 0 answered UA; if not and raw AT works, fall back to raw passthrough on bridge 0
    init = drain_read(at_fd, 0.5)
    frames = parser.feed(init)
    if not any(d == 0 and (c & ~CTRL_PF) == CTRL_UA for d, c, _, _ in frames):
        os.write(at_fd, b"AT\r\n")
        raw_rx = drain_read(at_fd, 0.5)
        if b"OK" in raw_rx:
            raw_mode = True
            print("[bridge] Modem using raw AT mode on bridge 0", flush=True)
        else:
            print(f"[bridge] CMUX mode active (init frames={len(frames)})", flush=True)
    else:
        print("[bridge] CMUX SABM/UA handshake OK!", flush=True)

    watch_fds = [at_fd] + list(fd_to_dlci.keys())
    while True:
        r, _, _ = select.select(watch_fds, [], [], 1.0)
        for fd in r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                continue
            if not chunk:
                continue
            if fd == at_fd:
                if raw_mode:
                    try:
                        os.write(dlci_to_fd[1], chunk)
                    except OSError:
                        pass
                else:
                    for dlci, ctrl, info, _ok in parser.feed(chunk):
                        if (ctrl & ~CTRL_PF) == CTRL_UIH and dlci in dlci_to_fd and info:
                            try:
                                os.write(dlci_to_fd[dlci], info)
                            except OSError:
                                pass
                        elif (ctrl & ~CTRL_PF) == CTRL_SABM:
                            os.write(at_fd, build_frame(dlci, CTRL_UA | CTRL_PF, cr=0))
            else:
                dlci = fd_to_dlci[fd]
                if raw_mode:
                    if dlci == 1:
                        os.write(at_fd, chunk)
                else:
                    # Chunk into <=127B UIH frames
                    for off in range(0, len(chunk), 120):
                        os.write(at_fd, build_frame(dlci, CTRL_UIH, chunk[off : off + 120]))


_RE_REG_QUERY = re.compile(
    rb'(\+(?:CREG|CEREG|CGREG):\s*)(\d+),(\d+),"([0-9A-Fa-f]+)","([0-9A-Fa-f]+)",(\d+)(?:,"[0-9A-Fa-f]*")?(?:,\d+,\d+)'
)
_RE_REG_URC = re.compile(
    rb'(\+(?:CREG|CEREG|CGREG):\s*)(\d+),"([0-9A-Fa-f]+)","([0-9A-Fa-f]+)",(\d+)(?:,"[0-9A-Fa-f]*")?(?:,\d+,\d+)'
)
_RE_CSCB = re.compile(
    rb'(\+CSCB:\s*\d+,"[^"]*","[^"]*"),\d+'
)
_RE_COMMA_SPACE = re.compile(
    rb'(\+(?:CPMS|CNMI|CLIP|CSCS|CSMS|CMTI|CMT|CMGL|CMGR|CLCC):[^\r\n]*)'
)
_RE_CLIP_INTL = re.compile(
    rb'(\+CLIP:\s*)"([0-9]+)"\s*,\s*145\b'
)
_RE_CLCC_LINE = re.compile(
    rb'(\+CLCC:\s*)(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([^,\r\n]*?)\s*,\s*(\d+))?[^\r\n]*'
)
_VOICE_SMS_LOG_KEYS = (
    b"RING", b"+CRING:", b"+CLIP:", b"+CLCC:", b"+CMTI:", b"+CMT:",
    b"+CMGR:", b"+CMGL:", b"+EAIC:", b"+CMS ERROR",
)
_MTK_DROP_URCS = (
    b"+ECPI:", b"+ESPEECH:", b"+ECSQ:", b"+CEN1:", b"+CEN2:",
    b"+EIF:", b"+EWIFIPDNACT:", b"+EPDN:", b"+EDRETRY:",
    b"+CIREPI:", b"+CNEMS1:", b"+EIND:", b"+EOPS:", b"+ECCAUSE:",
    b"+EREJINFO:", b"+EREGINFO:", b"+EIMSCFG:",
    b"+EUSIM:", b"+ESIMIND:", b"+ESIMECC:", b"+ESMLSTATUS:",
    b"+EFUN:", b"+ERAT:", b"+EPIN:", b"+ECME:",
)


def _norm_clcc(m):
    idx, d, st, mode, mpty, num, ntype = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7), m.group(8)
    base = b"+CLCC: " + b",".join((idx, d, st, mode, mpty))
    if num is not None and ntype is not None:
        n = num.strip()
        # Type 145 = international: ensure leading '+' inside quotes so callbacks & contact lookup match
        if ntype == b"145" and len(n) >= 3 and n.startswith(b'"') and n.endswith(b'"') and not n.startswith(b'"+'):
            n = b'"+' + n[1:]
        return base + b"," + n + b"," + ntype
    return base


def normalize_mtk_at(data: bytes) -> bytes:
    """Normalize MediaTek MOLY.LR13 extended CREG/CGREG/CEREG/CSCB/CLCC/SMS responses to 3GPP TS 27.007."""
    if b"+" not in data:
        return data
    # Drop noisy MediaTek-only URCs that can break ModemManager voice/SMS parsers
    if any(p in data for p in _MTK_DROP_URCS):
        kept = []
        for ln in data.splitlines(keepends=True):
            st = ln.strip()
            if st and any(st.startswith(p) for p in _MTK_DROP_URCS):
                continue
            kept.append(ln)
        data = b"".join(kept)
        if not data:
            return data
    if b"+C" not in data:
        return data
    # Query form: +C[E|G]REG: <n>,<stat>,"<lac>","<ci>",<act>[,"<rac>"],<cause_t>,<cause>
    def _q_repl(m):
        prefix, n, stat, lac, ci, act = m.groups()
        n_norm = b"2" if n == b"3" else n
        return prefix + n_norm + b"," + stat + b',"' + lac + b'","' + ci + b'",' + act

    data = _RE_REG_QUERY.sub(_q_repl, data)
    # URC form: +C[E|G]REG: <stat>,"<lac>","<ci>",<act>[,"<rac>"],<cause_t>,<cause>
    data = _RE_REG_URC.sub(rb'\1\2,"\3","\4",\5', data)
    # +CSCB: <mode>,"<mids>","<dcss>",<extra> -> 3 fields
    data = _RE_CSCB.sub(rb'\1', data)
    # +CLCC: normalize MediaTek spaces, international '+' prefix & extra trailing fields
    if b"+CLCC:" in data:
        data = _RE_CLCC_LINE.sub(_norm_clcc, data)
    # +CLIP: ensure international (type 145) caller ID includes leading '+'
    if b"+CLIP:" in data:
        data = _RE_CLIP_INTL.sub(rb'\1"+\2",145', data)
    # Strip MTK spaces after commas in +CPMS/+CNMI/+CLIP/+CSCS/+CSMS/+CMTI/+CMT/+CMGL/+CMGR/+CLCC lines
    data = _RE_COMMA_SPACE.sub(lambda m: m.group(1).replace(b", ", b","), data)
    return data


def _write_all(fd: int, data: bytes):
    off = 0
    while off < len(data):
        try:
            n = os.write(fd, data[off:])
            off += n
        except BlockingIOError:
            time.sleep(0.005)
        except OSError:
            break


def _wait_at_cmd(at_fd: int, cmd: str, timeout: float = 2.0) -> bytes:
    _write_all(at_fd, (cmd + "\r\n").encode())
    out = bytearray()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r, _, _ = select.select([at_fd], [], [], min(0.15, max(0.01, end - time.monotonic())))
        if not r:
            continue
        try:
            chunk = os.read(at_fd, 4096)
        except BlockingIOError:
            continue
        if not chunk:
            break
        out.extend(chunk)
        if b"\r\nOK\r\n" in out or b"\r\nERROR\r\n" in out or b"+CME ERROR" in out:
            time.sleep(0.05)
            out.extend(drain_read(at_fd, 0.05))
            break
    return bytes(out)


def preinit_modem(at_fd: int, erat: int = 1):
    """Wait for HS3 AT readiness, disable MD deep sleep, set RAT, and power on USIM (CFUN=1)."""
    print("[raw-bridge] waiting for MD1 AT readiness...", flush=True)
    ready = False
    for _ in range(40):
        resp = _wait_at_cmd(at_fd, "AT", timeout=0.6)
        if b"OK" in resp:
            ready = True
            break
        time.sleep(0.25)
    print(f"[raw-bridge] MD1 AT ready={ready}", flush=True)
    if not ready:
        return
    for cmd, wt in (
        ("ATE0", 0.8),
        ("AT+ESLP=0", 0.8),
        ("AT+EDALLOW=1", 0.8),
        (f"AT+ERAT={erat}", 1.5),
        ("AT+CEMODE=1", 0.8),
        ("AT+CEVDP=1", 0.8),
        ("AT+EIMSPS=0", 0.8),
        ("AT+EAIC=3", 0.8),
        ("AT+CLIP=1", 0.8),
        ("AT+CRC=1", 0.8),
        ("AT+COLP=0", 0.8),
        ("AT+CFUN=1", 5.0),
    ):
        resp = _wait_at_cmd(at_fd, cmd, timeout=wt)
        print(f"[raw-bridge] init {cmd} -> {resp.strip()!r}", flush=True)
    # Wait up to 8s for USIM slot to report +CPIN: so ModemManager never probes before SIM power-on
    for _ in range(16):
        resp = _wait_at_cmd(at_fd, "AT+CPIN?", timeout=0.8)
        if b"+CPIN:" in resp:
            print(f"[raw-bridge] USIM ready: {resp.strip()!r}", flush=True)
            break
        time.sleep(0.4)
    # Allow USIM EF/PIN-retry state to settle before exposing ttyMTMD0 to ModemManager
    time.sleep(1.0)
    _wait_at_cmd(at_fd, "AT+CPIN?", timeout=0.8)
    # Drain any trailing startup URCs
    leftover = drain_read(at_fd, 0.5)
    if leftover:
        print(f"[raw-bridge] drained post-init URCs ({len(leftover)}B)", flush=True)


def _exec_ctrl_client(at_fd: int, conn: socket.socket):
    """Execute one or more AT commands received on /run/begonia-at.sock atomically."""
    try:
        conn.settimeout(2.0)
        req = b""
        while len(req) < 8192:
            chunk = conn.recv(4096)
            if not chunk:
                break
            req += chunk
            if b"\n" in req:
                break
        text = req.decode("latin1", "replace").strip()
        if not text:
            return
        # Support either ';;' separated batch or newline separated commands
        parts = []
        for line in text.replace("\r", "\n").split("\n"):
            for sub in line.split(";;"):
                s = sub.strip()
                if s:
                    parts.append(s)
        out_chunks = []
        for cmd in parts:
            wt = 8.0 if "CGACT=1" in cmd.upper() else 2.5
            resp = _wait_at_cmd(at_fd, cmd, timeout=wt)
            out_chunks.append(f"=== {cmd} ===\n{resp.decode('latin1', 'replace').strip()}\n".encode("utf-8"))
        conn.sendall(b"".join(out_chunks))
    except Exception as e:
        try:
            conn.sendall(f"ERROR: {e}\n".encode("utf-8"))
        except OSError:
            pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


def run_raw_bridge(dev_path: str, bridge_path: str, trace: bool = False,
                   do_init: bool = False, erat: int = 1, ready_file: str = "",
                   ctrl_sock: str = "/run/begonia-at.sock"):
    """Direct raw-AT bidirectional bridge: /dev/ccci_at0 <-> /dev/mtk-at-bridge0 (/dev/ttyMTMD0),
    with a root-only Unix control socket for zero-interruption DPMAIF data bringup."""
    while not os.path.exists(dev_path):
        time.sleep(0.1)
    at_fd = os.open(dev_path, os.O_RDWR | os.O_NONBLOCK)
    # Drain any stale boot URCs and optionally run pre-init BEFORE opening mtk-at-bridge0
    # so ModemManager cannot probe ttyMTMD0 until USIM is powered on.
    init = drain_read(at_fd, 0.4)
    if init:
        print(f"[raw-bridge] drained startup URCs: {init!r}", flush=True)
    if do_init:
        preinit_modem(at_fd, erat=erat)
    while not os.path.exists(bridge_path):
        time.sleep(0.1)
    br_fd = os.open(bridge_path, os.O_RDWR | os.O_NONBLOCK)

    ctrl_srv = None
    if ctrl_sock:
        try:
            if os.path.exists(ctrl_sock):
                os.unlink(ctrl_sock)
            ctrl_srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            ctrl_srv.bind(ctrl_sock)
            os.chmod(ctrl_sock, 0o600)
            ctrl_srv.listen(4)
            ctrl_srv.setblocking(False)
            print(f"[raw-bridge] control socket listening on {ctrl_sock}", flush=True)
        except OSError as e:
            print(f"[raw-bridge] WARNING: failed to bind {ctrl_sock}: {e}", flush=True)
            ctrl_srv = None

    print(f"[raw-bridge] {dev_path} (fd={at_fd}) <-> {bridge_path} (fd={br_fd}) trace={trace}", flush=True)
    if ready_file:
        try:
            with open(ready_file, "w") as rf:
                rf.write("ready\n")
        except OSError:
            pass
    t0 = time.monotonic()
    tx_buf = bytearray()
    tx_ts = 0.0
    rx_buf = bytearray()
    rx_ts = 0.0
    mm_busy_until = 0.0
    pending_ctrl = None
    pending_ctrl_since = 0.0

    def _forward_mm_to_md(payload: bytes, now_ts: float):
        nonlocal mm_busy_until
        # Block serial PPP dial (ATD*99...) so ModemManager/NM never hijacks ttyMTMD0;
        # hardware DPMAIF (ccmni0) carries mobile IPv4 packets instead. Voice calls (ATD...;) pass through.
        upper = payload.strip().upper()
        if upper.startswith(b"ATD*99") or upper.startswith(b"ATDT*99"):
            if trace:
                print(f"[{now_ts-t0:6.2f}s] BLOCKED PPP dial {payload!r} -> NO CARRIER", flush=True)
            _write_all(br_fd, b"\r\nNO CARRIER\r\n")
            return
        if trace:
            print(f"[{now_ts-t0:6.2f}s] MM->MD ({len(payload)}B): {payload!r}", flush=True)
        mm_busy_until = now_ts + 0.35
        _write_all(at_fd, payload)

    def _forward_md_to_mm(raw: bytes, now_ts: float):
        nonlocal mm_busy_until
        norm = normalize_mtk_at(raw)
        if trace:
            print(f"[{now_ts-t0:6.2f}s] MD->MM ({len(norm)}B): {norm!r}", flush=True)
        elif any(k in raw for k in _VOICE_SMS_LOG_KEYS):
            print(f"[{now_ts-t0:6.2f}s] VOICE/SMS raw={raw!r} norm={norm!r}", flush=True)
        if b"\nOK\r" in norm or b"\nERROR\r" in norm or b"+CME ERROR" in norm or b"+CMS ERROR" in norm:
            mm_busy_until = 0.0
        _write_all(br_fd, norm)

    while True:
        watch = [at_fd, br_fd]
        if ctrl_srv is not None and pending_ctrl is None:
            watch.append(ctrl_srv)
        timeout = 0.015 if (tx_buf or rx_buf or pending_ctrl is not None) else 0.5
        r, _, _ = select.select(watch, [], [], timeout)
        now = time.monotonic()
        for fd in r:
            if ctrl_srv is not None and fd is ctrl_srv:
                try:
                    pending_ctrl, _ = ctrl_srv.accept()
                    pending_ctrl_since = now
                except OSError:
                    pass
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                continue
            if not chunk:
                continue
            if fd == br_fd:
                tx_buf.extend(chunk)
                tx_ts = now
                if b"\r" in tx_buf or b"\n" in tx_buf or b"\x1a" in tx_buf or len(tx_buf) >= 256:
                    payload = bytes(tx_buf)
                    tx_buf.clear()
                    _forward_mm_to_md(payload, now)
            else:
                rx_buf.extend(chunk)
                rx_ts = now
                if b"\n" in rx_buf or len(rx_buf) >= 512:
                    raw = bytes(rx_buf)
                    rx_buf.clear()
                    _forward_md_to_mm(raw, now)
        # Flush partial buffers after 15 ms idle
        if tx_buf and (now - tx_ts) >= 0.015:
            payload = bytes(tx_buf)
            tx_buf.clear()
            _forward_mm_to_md(payload, now)
        if rx_buf and (now - rx_ts) >= 0.015:
            raw = bytes(rx_buf)
            rx_buf.clear()
            _forward_md_to_mm(raw, now)
        # Service pending control-socket request once ModemManager AT channel is idle
        if pending_ctrl is not None and not tx_buf and not rx_buf:
            if now >= mm_busy_until or (now - pending_ctrl_since) >= 1.5:
                conn = pending_ctrl
                pending_ctrl = None
                _exec_ctrl_client(at_fd, conn)
                mm_busy_until = 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="/dev/ccci_at0")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--bridge", action="store_true")
    ap.add_argument("--raw-bridge", action="store_true")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--erat", type=int, default=1)
    ap.add_argument("--ready-file", default="")
    ap.add_argument("--ctrl-sock", default="/run/begonia-at.sock")
    ap.add_argument("--pin", default="")
    ap.add_argument("--bridges", nargs="+", default=["/dev/mtk-at-bridge0", "/dev/mtk-at-bridge1"])
    args = ap.parse_args()
    if args.raw_bridge:
        run_raw_bridge(
            args.dev,
            args.bridges[0],
            trace=args.trace,
            do_init=args.init,
            erat=args.erat,
            ready_file=args.ready_file,
            ctrl_sock=args.ctrl_sock,
        )
    elif args.bridge:
        run_bridge(args.dev, args.bridges)
    else:
        run_probe(args.dev, args.pin)


if __name__ == "__main__":
    main()
