#!/usr/bin/env python3
"""Begonia split-Y touchscreen daemon with unified slot continuity & seam hold.

Hardware/firmware behavior measured on /dev/input/event2 (1080x2340):
1. Right half (x >= 550) reports inverted Y (2339 - y).
2. A single finger crossing x in [420..660] can split into two slots:
   left edge (~491) and right edge (~592), OR briefly drop for 20-60ms
   during a fast horizontal swipe across the seam gap.

Fix:
- Always map the primary finger to output slot 0 with ONE stable tracking ID.
- Merge any simultaneous seam pair (|y1-y2| <= 260) into their midpoint on slot 0.
- Hold a seam lift for up to 75ms before emitting UP: if the finger resumes on
  the other side of the seam at a similar Y, continue the SAME touch with zero
  extra UP/DOWN events.
- Suppress quick bounce downs (< 250ms) at the same seam spot after a real lift.
"""
import fcntl
import glob
import os
import select
import struct
import sys
import time

X_MAX = 1079
Y_MAX = 2339
X_SPLIT = 550
BAND_LO = 490
BAND_HI = 605

SEAM_L_LO, SEAM_L_HI = 420, 525
SEAM_R_LO, SEAM_R_HI = 555, 660
SEAM_MAX_DY = 260

HOLD_SEC = 0.070
HOLD_FRAME_SEC = 0.018
HOLD_X_LO, HOLD_X_HI = 410, 680
HOLD_MAX_DY = 220

BOUNCE_X_LO, BOUNCE_X_HI = 420, 660
BOUNCE_SEC = 0.080
BOUNCE_DX = 140
BOUNCE_DY = 180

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


def detect_native_match():
    try:
        lcm = open("/proc/device-tree/chosen/atag,videolfb", "rb").read().decode("latin1", "ignore").lower()
        hw = "tianma" if "tianma" in lcm else ("csot" if "csot" in lcm else None)
        if not hw:
            return None
        fw = open("/proc/device-tree/soc/spi@11019000/touchscreen@0/firmware-name", "rb").read().decode("latin1", "ignore").strip("\x00\r\n ")
        dt = "tianma" if "tianma" in fw else ("csot" if "csot" in fw else None)
        if dt == hw:
            return f"native {hw} panel matches DTB ({fw})"
        cur_p = f"/lib/firmware/{fw}.zst"
        hw_p = f"/lib/firmware/novatek/nt36672a_begonia_{hw}.bin.zst"
        if os.path.exists(cur_p) and os.path.exists(hw_p):
            if open(cur_p, "rb").read() == open(hw_p, "rb").read():
                return f"{cur_p} already matches native {hw} firmware"
    except OSError:
        pass
    return None


def main():
    reason = detect_native_match()
    if reason:
        print(f"begonia-touch-fix: {reason}; split-Y hack not needed, exiting cleanly", flush=True)
        sys.exit(0)

    dev_path = None
    for _ in range(30):
        dev_path = find_touch_dev("spi1.0")
        if dev_path:
            break
        time.sleep(0.5)
    if not dev_path:
        print("ERROR: spi1.0 touchscreen not found", file=sys.stderr)
        sys.exit(1)

    fd = os.open(dev_path, os.O_RDONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, EVIOCGRAB, 1)
    u = setup_uinput()
    print(f"begonia-touch-fix: grabbed {dev_path} -> uinput (slot-0 + 75ms seam-hold ON)", flush=True)

    cur_slot = 0
    raw_slots = {}
    out_state = {}
    out_slot = -1
    next_tid = 1
    btn_touch_down = False
    primary_tid = None
    primary_pos = None
    hold_until = None
    last_seam_up = None

    def alloc_tid():
        nonlocal next_tid
        t = next_tid
        next_tid = (next_tid % 60000) + 1
        return t

    def ensure_slot(s):
        if s not in raw_slots:
            raw_slots[s] = {"tid": -1, "x": 0, "y": 0, "prev_y": None, "active": False}
        return raw_slots[s]

    def flush_output(desired):
        nonlocal out_slot, btn_touch_down
        changed = False
        for s in sorted(list(out_state.keys())):
            if s not in desired:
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

    def build_output(force_check=False):
        nonlocal primary_tid, primary_pos, hold_until, last_seam_up
        now = time.monotonic()

        active = []
        for s in sorted(raw_slots):
            st = raw_slots[s]
            if not st["active"]:
                continue
            x = st["x"]
            y = fix_y(x, st["y"], st["prev_y"])
            st["prev_y"] = y
            active.append([s, st["tid"], x, y])

        if not active:
            if primary_tid is not None and primary_pos is not None:
                px, py = primary_pos
                dur = HOLD_SEC if HOLD_X_LO <= px <= HOLD_X_HI else HOLD_FRAME_SEC
                if hold_until is None:
                    hold_until = now + dur
                if now < hold_until:
                    return {0: (primary_tid, px, py)}
                if BOUNCE_X_LO <= px <= BOUNCE_X_HI:
                    last_seam_up = (now, px, py)
            hold_until = None
            primary_tid = None
            primary_pos = None
            return {}

        # Active touch arrived: merge any seam-split pair into one midpoint
        merged = []
        used = set()
        for i in range(len(active)):
            if i in used:
                continue
            s1, t1, x1, y1 = active[i]
            matched = False
            if SEAM_L_LO <= x1 <= SEAM_L_HI or SEAM_R_LO <= x1 <= SEAM_R_HI:
                for j in range(i + 1, len(active)):
                    if j in used:
                        continue
                    s2, t2, x2, y2 = active[j]
                    opp = (
                        (SEAM_L_LO <= x1 <= SEAM_L_HI and SEAM_R_LO <= x2 <= SEAM_R_HI)
                        or (SEAM_R_LO <= x1 <= SEAM_R_HI and SEAM_L_LO <= x2 <= SEAM_L_HI)
                    )
                    if opp and abs(y1 - y2) <= SEAM_MAX_DY:
                        merged.append((t1, (x1 + x2) // 2, (y1 + y2) // 2))
                        used.add(i)
                        used.add(j)
                        matched = True
                        break
            if not matched:
                merged.append((t1, x1, y1))
                used.add(i)

        if primary_pos is not None and len(merged) > 1:
            px0, py0 = primary_pos
            merged.sort(key=lambda m: (m[1] - px0) ** 2 + (m[2] - py0) ** 2)

        _, px, py = merged[0]

        # If we were holding a seam lift, seamlessly continue if Y matches
        if hold_until is not None and primary_pos is not None:
            if abs(py - primary_pos[1]) <= HOLD_MAX_DY:
                hold_until = None
            else:
                # Far away Y: treat as a real new touch
                hold_until = None
                primary_tid = None

        if (
            primary_tid is None
            and last_seam_up is not None
            and BOUNCE_X_LO <= px <= BOUNCE_X_HI
            and (now - last_seam_up[0]) <= BOUNCE_SEC
            and abs(px - last_seam_up[1]) <= BOUNCE_DX
            and abs(py - last_seam_up[2]) <= BOUNCE_DY
        ):
            return {}

        if primary_tid is None:
            primary_tid = alloc_tid()
        primary_pos = (px, py)
        hold_until = None

        desired = {0: (primary_tid, px, py)}
        for idx, (tid, x, y) in enumerate(merged[1:], start=1):
            desired[idx] = (tid, x, y)
        return desired

    try:
        while True:
            timeout = 0.005 if hold_until is not None else 0.5
            r, _, _ = select.select([fd], [], [], timeout)
            if not r:
                if hold_until is not None and time.monotonic() >= hold_until:
                    flush_output(build_output(force_check=True))
                continue
            try:
                buf = os.read(fd, EV_SZ * 32)
            except BlockingIOError:
                continue
            if not buf:
                break
            for off in range(0, len(buf) - (len(buf) % EV_SZ), EV_SZ):
                _, _, typ, code, val = struct.unpack_from(EV_FMT, buf, off)
                if typ == EV_ABS:
                    if code == ABS_MT_SLOT:
                        cur_slot = val
                    elif code == ABS_MT_TRACKING_ID:
                        st = ensure_slot(cur_slot)
                        st["tid"] = val
                        st["active"] = val != -1
                        if not st["active"]:
                            st["prev_y"] = None
                    elif code == ABS_MT_POSITION_X:
                        ensure_slot(cur_slot)["x"] = val
                    elif code == ABS_MT_POSITION_Y:
                        ensure_slot(cur_slot)["y"] = val
                elif typ == EV_SYN and code == SYN_REPORT:
                    flush_output(build_output())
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
