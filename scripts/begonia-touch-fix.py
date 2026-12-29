#!/usr/bin/env python3
"""Fix begonia split-Y touchscreen, merge seam-split touches, and debounce seam taps.

Hardware/firmware behavior measured on /dev/input/event2 (1080x2340):
1. Right half (x >= 550) reports inverted Y (2339 - y).
2. A single finger touching x in [500..580] splits into two simultaneous slots:
   left edge (~495) and right edge (~585). We merge them into one midpoint slot.
3. On tap/release inside the seam band, one edge can bounce within ~120ms causing
   a duplicate digit (e.g. pressing '0' once enters '00'). We suppress bounce downs.
"""
import fcntl
import glob
import os
import struct
import sys
import time

X_MAX = 1079
Y_MAX = 2339
X_SPLIT = 550
BAND_LO = 525
BAND_HI = 580

SEAM_L_LO, SEAM_L_HI = 450, 520
SEAM_R_LO, SEAM_R_HI = 560, 630
SEAM_MAX_DY = 260

# Anti-bounce window for taps inside the seam band
BOUNCE_X_LO, BOUNCE_X_HI = 420, 660
BOUNCE_SEC = 0.28
BOUNCE_DX = 180
BOUNCE_DY = 220

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

SYN_REPORT = 0x00
BTN_TOUCH = 0x14a

ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2f
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

INPUT_PROP_DIRECT = 0x01

EVIOCGRAB = 0x40044590
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_SET_PROPBIT = 0x4004556e
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_ABS_SETUP = 0x401c5504
UI_DEV_SETUP = 0x405c5503

EV_FMT = "llHHi"
EV_SZ = struct.calcsize(EV_FMT)


def find_touch_dev(name="spi1.0"):
    for path in sorted(glob.glob("/sys/class/input/event*/device/name")):
        try:
            with open(path, "r") as f:
                if f.read().strip() == name:
                    ev = path.split("/")[4]
                    return f"/dev/input/{ev}"
        except OSError:
            continue
    return None


def fix_y(x, raw_y, prev_y):
    inv_y = Y_MAX - raw_y
    if BAND_LO <= x <= BAND_HI and prev_y is not None:
        return inv_y if abs(inv_y - prev_y) < abs(raw_y - prev_y) else raw_y
    return inv_y if x >= X_SPLIT else raw_y


def setup_uinput():
    u = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(u, UI_SET_EVBIT, EV_SYN)
    fcntl.ioctl(u, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(u, UI_SET_EVBIT, EV_ABS)
    fcntl.ioctl(u, UI_SET_KEYBIT, BTN_TOUCH)
    fcntl.ioctl(u, UI_SET_PROPBIT, INPUT_PROP_DIRECT)

    abs_specs = [
        (ABS_X, 0, X_MAX),
        (ABS_Y, 0, Y_MAX),
        (ABS_MT_SLOT, 0, 9),
        (ABS_MT_POSITION_X, 0, X_MAX),
        (ABS_MT_POSITION_Y, 0, Y_MAX),
        (ABS_MT_TRACKING_ID, 0, 65535),
    ]
    for code, mn, mx in abs_specs:
        fcntl.ioctl(u, UI_SET_ABSBIT, code)
        absinfo = struct.pack("iiiiii", 0, mn, mx, 0, 0, 0)
        fcntl.ioctl(u, UI_ABS_SETUP, struct.pack("Hxx", code) + absinfo)

    setup = struct.pack("HHHH80sI", 0x1c, 0x0001, 0x0001, 0x0001, b"begonia-touch-fixed", 0)
    fcntl.ioctl(u, UI_DEV_SETUP, setup)
    fcntl.ioctl(u, UI_DEV_CREATE)
    return u


def emit(u, typ, code, val):
    os.write(u, struct.pack(EV_FMT, 0, 0, typ, code, val))


def main():
    dev_path = None
    for _ in range(30):
        dev_path = find_touch_dev("spi1.0")
        if dev_path:
            break
        time.sleep(0.5)
    if not dev_path:
        print("ERROR: spi1.0 touchscreen not found", file=sys.stderr)
        sys.exit(1)

    fd = os.open(dev_path, os.O_RDONLY)
    fcntl.ioctl(fd, EVIOCGRAB, 1)
    u = setup_uinput()
    print(f"begonia-touch-fix: grabbed {dev_path} -> uinput (X_SPLIT={X_SPLIT}, seam-merge+debounce ON)", flush=True)

    cur_slot = 0
    raw_slots = {}
    out_state = {}
    out_slot = -1
    next_tid = 1
    btn_touch_down = False
    merged_prev = None
    last_seam_up = None  # (ts, x, y)
    suppressed_bounce_tids = set()

    def ensure_slot(s):
        if s not in raw_slots:
            raw_slots[s] = {"tid": -1, "x": 0, "y": 0, "prev_y": None, "active": False}
        return raw_slots[s]

    def build_output():
        nonlocal next_tid, merged_prev
        now = time.monotonic()
        active = []
        for s in sorted(raw_slots):
            st = raw_slots[s]
            if not st["active"]:
                continue
            tid = st["tid"]
            if tid in suppressed_bounce_tids:
                continue
            x = st["x"]
            y = fix_y(x, st["y"], st["prev_y"])
            st["prev_y"] = y
            # Suppress phantom bounce down right after a seam lift
            if (
                last_seam_up is not None
                and s not in out_state
                and BOUNCE_X_LO <= x <= BOUNCE_X_HI
                and (now - last_seam_up[0]) <= BOUNCE_SEC
                and abs(x - last_seam_up[1]) <= BOUNCE_DX
                and abs(y - last_seam_up[2]) <= BOUNCE_DY
            ):
                suppressed_bounce_tids.add(tid)
                continue
            active.append((s, tid, x, y))

        suppressed = set()
        desired = {}
        left_cands = [a for a in active if SEAM_L_LO <= a[2] <= SEAM_L_HI]
        right_cands = [a for a in active if SEAM_R_LO <= a[2] <= SEAM_R_HI]
        for lc in left_cands:
            if lc[0] in suppressed:
                continue
            for rc in right_cands:
                if rc[0] in suppressed:
                    continue
                if abs(lc[3] - rc[3]) <= SEAM_MAX_DY:
                    mx = (lc[2] + rc[2]) // 2
                    my = (lc[3] + rc[3]) // 2
                    if merged_prev is not None:
                        tid = merged_prev
                    else:
                        tid = out_state[0][0] if 0 in out_state else next_tid
                        if tid == next_tid:
                            next_tid = (next_tid % 60000) + 1
                    merged_prev = tid
                    desired[0] = (tid, mx, my)
                    suppressed.add(lc[0])
                    suppressed.add(rc[0])
                    break

        if not suppressed:
            merged_prev = None

        for s, tid, x, y in active:
            if s in suppressed:
                continue
            target = s
            while target in desired:
                target += 1
            desired[target] = (tid, x, y)
        return desired

    try:
        while True:
            buf = os.read(fd, EV_SZ * 32)
            if not buf:
                break
            for off in range(0, len(buf) - (len(buf) % EV_SZ), EV_SZ):
                _, _, typ, code, val = struct.unpack_from(EV_FMT, buf, off)
                if typ == EV_ABS:
                    if code == ABS_MT_SLOT:
                        cur_slot = val
                    elif code == ABS_MT_TRACKING_ID:
                        st = ensure_slot(cur_slot)
                        if val == -1 and st["tid"] in suppressed_bounce_tids:
                            suppressed_bounce_tids.discard(st["tid"])
                        st["tid"] = val
                        st["active"] = val != -1
                        if not st["active"]:
                            st["prev_y"] = None
                    elif code == ABS_MT_POSITION_X:
                        ensure_slot(cur_slot)["x"] = val
                    elif code == ABS_MT_POSITION_Y:
                        ensure_slot(cur_slot)["y"] = val
                elif typ == EV_SYN and code == SYN_REPORT:
                    desired = build_output()
                    changed = False
                    now = time.monotonic()
                    for s in sorted(list(out_state.keys())):
                        if s not in desired:
                            _, lx, ly = out_state[s]
                            if BOUNCE_X_LO <= lx <= BOUNCE_X_HI and not desired:
                                last_seam_up = (now, lx, ly)
                            if out_slot != s:
                                emit(u, EV_ABS, ABS_MT_SLOT, s)
                                out_slot = s
                            emit(u, EV_ABS, ABS_MT_TRACKING_ID, -1)
                            del out_state[s]
                            changed = True
                    for s in sorted(desired.keys()):
                        tid, x, y = desired[s]
                        prev = out_state.get(s)
                        if prev == (tid, x, y):
                            continue
                        if out_slot != s:
                            emit(u, EV_ABS, ABS_MT_SLOT, s)
                            out_slot = s
                        if prev is None or prev[0] != tid:
                            emit(u, EV_ABS, ABS_MT_TRACKING_ID, tid)
                        emit(u, EV_ABS, ABS_MT_POSITION_X, x)
                        emit(u, EV_ABS, ABS_MT_POSITION_Y, y)
                        out_state[s] = (tid, x, y)
                        changed = True
                    if desired:
                        ps = min(desired.keys())
                        _, px, py = desired[ps]
                        emit(u, EV_ABS, ABS_X, px)
                        emit(u, EV_ABS, ABS_Y, py)
                    any_active = bool(desired)
                    if any_active != btn_touch_down:
                        btn_touch_down = any_active
                        emit(u, EV_KEY, BTN_TOUCH, 1 if btn_touch_down else 0)
                        changed = True
                    if changed:
                        emit(u, EV_SYN, SYN_REPORT, 0)
    finally:
        try:
            fcntl.ioctl(u, UI_DEV_DESTROY)
        except OSError:
            pass
        os.close(u)
        try:
            fcntl.ioctl(fd, EVIOCGRAB, 0)
        except OSError:
            pass
        os.close(fd)


if __name__ == "__main__":
    main()
