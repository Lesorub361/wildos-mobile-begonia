#!/usr/bin/env python3
"""
Mobile SIM PIN unlock dialog for Wild OS Mobile on Redmi Note 8 Pro (begonia).
Watches ModemManager on system D-Bus; whenever a modem appears in 'locked'
state (UnlockRequired == 2 / MM_MODEM_LOCK_SIM_PIN), displays a touch-friendly
GTK4 (or GTK3 fallback) PIN entry dialog and calls Sim.SendPin + Modem.Enable.
"""

import os
import subprocess
import sys
import time

MM_BUS = "org.freedesktop.ModemManager1"
MM_PATH = "/org/freedesktop/ModemManager1"
IFACE_OM = "org.freedesktop.DBus.ObjectManager"
IFACE_MODEM = "org.freedesktop.ModemManager1.Modem"
IFACE_SIM = "org.freedesktop.ModemManager1.Sim"
IFACE_PROPS = "org.freedesktop.DBus.Properties"

MM_MODEM_LOCK_SIM_PIN = 2


def get_locked_modem():
    """Return (modem_path, sim_path, retries) if a SIM-PIN-locked modem exists, else None."""
    try:
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        res = bus.call_sync(
            MM_BUS, MM_PATH, IFACE_OM, "GetManagedObjects",
            None, None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        objs = res.unpack()[0]
        for mpath, ifaces in objs.items():
            m = ifaces.get(IFACE_MODEM)
            if not m:
                continue
            lock = int(m.get("UnlockRequired", 0))
            if lock == MM_MODEM_LOCK_SIM_PIN:
                sim_path = str(m.get("Sim", "/"))
                retries_map = m.get("UnlockRetries", {}) or {}
                retries = int(retries_map.get(MM_MODEM_LOCK_SIM_PIN, 3))
                if sim_path and sim_path != "/":
                    return (mpath, sim_path, retries)
    except Exception:
        return None
    return None


def send_sim_pin(modem_path: str, sim_path: str, pin: str):
    """Send PIN via ModemManager D-Bus; return (ok: bool, err_msg: str)."""
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    try:
        bus.call_sync(
            MM_BUS, sim_path, IFACE_SIM, "SendPin",
            GLib.Variant("(s)", (pin,)),
            None, Gio.DBusCallFlags.NONE, 15000, None,
        )
    except Exception as e:
        msg = str(e)
        if "IncorrectPassword" in msg or "incorrect" in msg.lower():
            return False, "Неверный PIN-код"
        return False, f"Ошибка: {msg.splitlines()[0][:80]}"

    # Wait briefly for ModemManager to re-create/unlock modem, then enable it
    time.sleep(2.5)
    try:
        res = bus.call_sync(
            MM_BUS, MM_PATH, IFACE_OM, "GetManagedObjects",
            None, None, Gio.DBusCallFlags.NONE, 3000, None,
        )
        objs = res.unpack()[0]
        for mpath, ifaces in objs.items():
            if IFACE_MODEM in ifaces:
                try:
                    bus.call_sync(
                        MM_BUS, mpath, IFACE_MODEM, "Enable",
                        GLib.Variant("(b)", (True,)),
                        None, Gio.DBusCallFlags.NONE, 10000, None,
                    )
                except Exception:
                    pass
    except Exception:
        pass
    return True, ""


def show_pin_dialog_gtk4(modem_path: str, sim_path: str, retries: int) -> bool:
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk, GLib

    unlocked = {"ok": False}

    class PinApp(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.begonia.SimPinUnlock")
            self.pin = ""
            self.retries = retries

        def do_activate(self):
            win = Gtk.ApplicationWindow(application=self, title="PIN-код SIM-карты")
            win.set_default_size(340, 520)

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            box.set_margin_top(44)
            box.set_margin_bottom(24)
            box.set_margin_start(24)
            box.set_margin_end(24)
            win.set_child(box)

            title = Gtk.Label(label="Введите PIN-код SIM-карты")
            title.add_css_class("title-2")
            box.append(title)

            self.sub = Gtk.Label(label=f"Осталось попыток: {self.retries}")
            box.append(self.sub)

            self.entry = Gtk.PasswordEntry()
            self.entry.set_show_peek_icon(True)
            self.entry.set_property("placeholder-text", "4–8 цифр")
            box.append(self.entry)

            self.err = Gtk.Label(label="")
            box.append(self.err)

            grid = Gtk.Grid(row_spacing=10, column_spacing=10)
            grid.set_row_homogeneous(True)
            grid.set_column_homogeneous(True)
            grid.set_hexpand(True)
            grid.set_vexpand(True)
            keys = [
                ("1", 0, 0), ("2", 1, 0), ("3", 2, 0),
                ("4", 0, 1), ("5", 1, 1), ("6", 2, 1),
                ("7", 0, 2), ("8", 1, 2), ("9", 2, 2),
                ("⌫", 0, 3), ("0", 1, 3), ("OK", 2, 3),
            ]
            for label, col, row in keys:
                btn = Gtk.Button(label=label)
                btn.set_size_request(76, 64)
                if label == "OK":
                    btn.add_css_class("suggested-action")
                    btn.connect("clicked", lambda _b: self.on_submit(win))
                elif label == "⌫":
                    btn.connect("clicked", lambda _b: self.on_backspace())
                else:
                    btn.connect("clicked", lambda _b, d=label: self.on_digit(d))
                grid.attach(btn, col, row, 1, 1)
            box.append(grid)

            cancel = Gtk.Button(label="Позже")
            cancel.connect("clicked", lambda _b: win.close())
            box.append(cancel)

            self.entry.connect("activate", lambda _e: self.on_submit(win))
            win.present()

        def on_digit(self, d: str):
            cur = self.entry.get_text()
            if len(cur) < 8:
                self.entry.set_text(cur + d)

        def on_backspace(self):
            cur = self.entry.get_text()
            if cur:
                self.entry.set_text(cur[:-1])

        def on_submit(self, win):
            pin = self.entry.get_text().strip()
            if len(pin) < 4 or not pin.isdigit():
                self.err.set_text("PIN должен содержать 4–8 цифр")
                return
            self.err.set_text("Проверка PIN...")
            while GLib.MainContext.default().iteration(False):
                pass
            ok, msg = send_sim_pin(modem_path, sim_path, pin)
            if ok:
                unlocked["ok"] = True
                win.close()
            else:
                self.entry.set_text("")
                info = get_locked_modem()
                if info:
                    self.retries = info[2]
                    self.sub.set_text(f"Осталось попыток: {self.retries}")
                self.err.set_text(msg)

    app = PinApp()
    app.run([])
    return unlocked["ok"]


def main():
    # Wait for graphical Wayland socket + ModemManager startup
    prompted_sim = None
    while True:
        info = get_locked_modem()
        if info is None:
            prompted_sim = None
            time.sleep(3.0)
            continue
        mpath, sim_path, retries = info
        if sim_path == prompted_sim:
            # User pressed "Later" for this SIM; do not nag until reboot or SIM change
            time.sleep(10.0)
            continue
        # Ensure Wayland display is available before popping window
        if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
            time.sleep(2.0)
            continue
        try:
            ok = show_pin_dialog_gtk4(mpath, sim_path, retries)
            if not ok:
                prompted_sim = sim_path
        except Exception as e:
            print(f"[begonia-sim-pin] UI error: {e}", flush=True)
            # Fallback: open Wild Settings directly if GTK4 is unavailable
            subprocess.Popen(["wild-settings"])
            prompted_sim = sim_path
        time.sleep(3.0)


if __name__ == "__main__":
    main()
