#!/usr/bin/env python3
"""Fix begonia split-Y touchscreen: right half (x >= 550) reports y = 2339 - y.
In the narrow overlap band x in [525..580], keep Y continuous with the previous sample.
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
    print(f"begonia-touch-fix: grabbed {dev_path} -> uinput (X_SPLIT={X_SPLIT}, band={BAND_LO}..{BAND_HI})", flush=True)

    cur_slot = 0
    slots = {}
    out_slot = -1
    btn_touch_down = False

    def ensure_slot(s):
        if s not in slots:
            slots[s] = {"tid": -1, "x": 0, "y": 0, "prev_y": None, "active": False, "dirty": False}
        return slots[s]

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
                        st["tid"] = val
                        st["active"] = val != -1
                        if not st["active"]:
                            st["prev_y"] = None
                        st["dirty"] = True
                    elif code == ABS_MT_POSITION_X:
                        st = ensure_slot(cur_slot)
                        st["x"] = val
                        st["dirty"] = True
                    elif code == ABS_MT_POSITION_Y:
                        st = ensure_slot(cur_slot)
                        st["y"] = val
                        st["dirty"] = True
                elif typ == EV_SYN and code == SYN_REPORT:
                    any_active = False
                    primary = None
                    for s in sorted(slots):
                        st = slots[s]
                        if st["active"]:
                            any_active = True
                            if primary is None:
                                primary = st
                        if not st["dirty"]:
                            continue
                        st["dirty"] = False
                        if out_slot != s:
                            emit(u, EV_ABS, ABS_MT_SLOT, s)
                            out_slot = s
                        emit(u, EV_ABS, ABS_MT_TRACKING_ID, st["tid"])
                        if st["active"]:
                            x = st["x"]
                            y = fix_y(x, st["y"], st["prev_y"])
                            st["prev_y"] = y
                            emit(u, EV_ABS, ABS_MT_POSITION_X, x)
                            emit(u, EV_ABS, ABS_MT_POSITION_Y, y)
                    if primary is not None:
                        px = primary["x"]
                        py = primary["prev_y"] if primary["prev_y"] is not None else fix_y(px, primary["y"], None)
                        emit(u, EV_ABS, ABS_X, px)
                        emit(u, EV_ABS, ABS_Y, py)
                    if any_active != btn_touch_down:
                        btn_touch_down = any_active
                        emit(u, EV_KEY, BTN_TOUCH, 1 if btn_touch_down else 0)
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
