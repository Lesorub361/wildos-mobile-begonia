#!/usr/bin/env python3
"""
Automatic MT6785 DPMAIF (ccmni0) Mobile Data controller for Wild OS Mobile (begonia).

Watches:
  - NetworkManager.WwanEnabled (toggled by Wild OS Quick Settings "Мобильная сеть" & Settings)
  - ModemManager modem state (unlocked & registered: state >= 8)
  - NetworkManager gsm.apn setting (re-connects if user edits APN in Wild Settings)

When WwanEnabled == True and the modem is registered on the carrier network,
brings up hardware DPMAIF ccmni0 via /usr/local/bin/begonia-data.sh (using
/run/begonia-at.sock without restarting ModemManager), configures IPv4 + route
+ systemd-resolved DNS. When WwanEnabled == False or modem drops/locks, brings
ccmni0 down cleanly.
"""

import os
import subprocess
import sys
import time

from gi.repository import Gio, GLib

MM_BUS = "org.freedesktop.ModemManager1"
MM_PATH = "/org/freedesktop/ModemManager1"
IFACE_OM = "org.freedesktop.DBus.ObjectManager"
IFACE_MODEM = "org.freedesktop.ModemManager1.Modem"

NM_BUS = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
NM_SETTINGS_PATH = "/org/freedesktop/NetworkManager/Settings"
IFACE_PROPS = "org.freedesktop.DBus.Properties"

MM_MODEM_STATE_REGISTERED = 8
CTRL_SOCK = "/run/begonia-at.sock"
DATA_BIN = "/usr/local/bin/begonia-data.sh"


def log(msg: str):
    print(f"[begonia-data-daemon] {msg}", flush=True)


def get_wwan_enabled(bus) -> bool:
    try:
        res = bus.call_sync(
            NM_BUS, NM_PATH, IFACE_PROPS, "Get",
            GLib.Variant("(ss)", (NM_BUS, "WwanEnabled")),
            None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        return bool(res.unpack()[0])
    except Exception:
        return False


def get_nm_gsm_apn(bus) -> str:
    try:
        res = bus.call_sync(
            NM_BUS, NM_SETTINGS_PATH, NM_BUS + ".Settings", "ListConnections",
            None, None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        for path in res.unpack()[0]:
            sres = bus.call_sync(
                NM_BUS, path, NM_BUS + ".Settings.Connection", "GetSettings",
                None, None, Gio.DBusCallFlags.NONE, 3000, None,
            )
            cfg = sres.unpack()[0]
            if cfg.get("connection", {}).get("type") == "gsm":
                gsm = cfg.get("gsm", {})
                apn = str(gsm.get("apn", "") or "").strip()
                auto = bool(gsm.get("auto-config", False))
                return "" if auto else apn
    except Exception:
        pass
    return ""


def get_modem_info(bus):
    """Return (state, unlock_required) for the highest-state ModemManager modem."""
    try:
        res = bus.call_sync(
            MM_BUS, MM_PATH, IFACE_OM, "GetManagedObjects",
            None, None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        objs = res.unpack()[0]
        best = (-1, 0)
        for _mpath, ifaces in objs.items():
            m = ifaces.get(IFACE_MODEM)
            if not m:
                continue
            st = int(m.get("State", -1))
            ul = int(m.get("UnlockRequired", 0))
            if st > best[0]:
                best = (st, ul)
        return best
    except Exception:
        return (-1, 0)


def ccmni_has_ip() -> bool:
    try:
        out = subprocess.check_output(
            ["ip", "-4", "-o", "addr", "show", "dev", "ccmni0"],
            stderr=subprocess.DEVNULL, text=True, timeout=3,
        )
        return "inet " in out
    except Exception:
        return False


def run_data(args):
    try:
        r = subprocess.run(
            [DATA_BIN] + args,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=30,
        )
        for line in r.stdout.splitlines():
            if "[begonia-data]" in line or "ERROR" in line:
                log(line)
        return r.returncode == 0
    except Exception as e:
        log(f"begonia-data.sh {args} failed: {e}")
        return False


def disable_nm_ppp_autoconnect():
    """Prevent NetworkManager from repeatedly dialing serial PPP (ATD*99#) over ttyMTMD0;
    hardware DPMAIF ccmni0 carries mobile data instead."""
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "TYPE,UUID,AUTOCONNECT", "connection", "show"],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        )
        for line in out.splitlines():
            parts = line.split(":")
            if len(parts) >= 3 and parts[0] == "gsm" and parts[2] == "yes":
                subprocess.run(
                    ["nmcli", "connection", "modify", parts[1], "connection.autoconnect", "no"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                )
                log(f"disabled NM PPP autoconnect on gsm profile {parts[1]} (DPMAIF ccmni0 owns data)")
    except Exception:
        pass


def main():
    log("starting DPMAIF ccmni0 automatic mobile-data controller")
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    active_apn = None
    fail_streak = 0
    next_try = 0.0
    last_ppp_check = 0.0
    locked_unknown_since = 0.0
    mm_unlock_refreshed = False

    while True:
        time.sleep(2.5)
        now = time.monotonic()
        if now - last_ppp_check >= 30.0:
            disable_nm_ppp_autoconnect()
            last_ppp_check = now
        wwan_on = get_wwan_enabled(bus)
        mstate, unlock_req = get_modem_info(bus)
        # Self-heal rare cold-boot race where MM generic plugin marks State=LOCKED (2)
        # with UnlockRequired=UNKNOWN (0), which makes Sim.SendPin reject valid PINs.
        if mstate == 2 and unlock_req == 0 and not mm_unlock_refreshed:
            if locked_unknown_since == 0.0:
                locked_unknown_since = now
            elif (now - locked_unknown_since) >= 8.0:
                mm_unlock_refreshed = True
                log("ModemManager stuck in LOCKED with UnlockRequired=UNKNOWN -> refreshing ModemManager once")
                try:
                    subprocess.run(
                        ["systemctl", "restart", "ModemManager.service"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                    )
                except Exception as e:
                    log(f"ModemManager refresh failed: {e}")
                continue
        else:
            locked_unknown_since = 0.0
        has_ip = ccmni_has_ip()
        sock_ready = os.path.exists(CTRL_SOCK)

        want_up = wwan_on and (mstate >= MM_MODEM_STATE_REGISTERED) and sock_ready
        custom_apn = get_nm_gsm_apn(bus) if want_up else ""

        if want_up:
            apn_changed = has_ip and (active_apn is not None) and (custom_apn != active_apn)
            if (not has_ip or apn_changed) and now >= next_try:
                if apn_changed:
                    log(f"APN changed ({active_apn!r} -> {custom_apn!r}), reconnecting ccmni0...")
                    run_data(["down"])
                log(f"modem state={mstate}, WwanEnabled=True -> activating ccmni0 (apn={custom_apn or 'auto'})")
                cmd = ["up", custom_apn] if custom_apn else ["up"]
                if run_data(cmd):
                    active_apn = custom_apn
                    fail_streak = 0
                else:
                    fail_streak = min(fail_streak + 1, 5)
                    backoff = min(60.0, 5.0 * (2 ** (fail_streak - 1)))
                    next_try = time.monotonic() + backoff
                    log(f"activation failed (streak={fail_streak}), retrying in {int(backoff)}s")
        else:
            fail_streak = 0
            next_try = 0.0
            if has_ip:
                log(f"bringing ccmni0 down (WwanEnabled={wwan_on}, modem_state={mstate})")
                run_data(["down"])
                active_apn = None


if __name__ == "__main__":
    main()
