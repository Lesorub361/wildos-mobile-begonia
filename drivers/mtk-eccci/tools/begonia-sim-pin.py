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


def show_pin_dialog_gtk3(modem_path: str, sim_path: str, retries: int) -> bool:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, Gdk, GLib

    unlocked = {"ok": False}

    css = b"""
    window { background-color: #090b12; color: #f4f6fb; }
    .pin-title { font-size: 22px; font-weight: 700; color: #ffffff; }
    .pin-sub { font-size: 13px; color: #9ba7be; }
    .pin-err { font-size: 13px; font-weight: 600; color: #ff8f87; }
    .pin-display {
        background-color: #131826; color: #ffffff;
        border: 1px solid rgba(143,180,255,0.34); border-radius: 18px;
        font-size: 28px; font-weight: 700; letter-spacing: 8px;
        padding: 14px 16px;
    }
    .pin-display-empty {
        color: #6b768f; font-size: 16px; font-weight: 500; letter-spacing: 0px;
    }
    button.pin-key {
        background-image: none; background-color: #151b29; color: #ffffff;
        border: 1px solid rgba(255,255,255,0.10); border-radius: 20px;
        font-size: 22px; font-weight: 600;
    }
    button.pin-key:active { background-color: #242f47; }
    button.pin-ok {
        background-image: none; background-color: #8fb4ff; color: #0c1328;
        border: none; border-radius: 20px; font-size: 17px; font-weight: 700;
    }
    button.pin-cancel {
        background-image: none; background-color: rgba(255,255,255,0.08); color: #cfd6e4;
        border: 1px solid rgba(255,255,255,0.10); border-radius: 16px; font-size: 15px; padding: 12px;
    }
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(css)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    win = Gtk.Window(title="PIN-код SIM-карты")
    win.set_decorated(False)
    win.set_default_size(360, 740)
    win.set_position(Gtk.WindowPosition.CENTER)
    win.connect("destroy", Gtk.main_quit)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    box.set_margin_top(72)
    box.set_margin_bottom(32)
    box.set_margin_start(24)
    box.set_margin_end(24)
    win.add(box)

    title = Gtk.Label(label="Введите PIN-код SIM-карты")
    title.get_style_context().add_class("pin-title")
    box.pack_start(title, False, False, 0)

    sub = Gtk.Label(label=f"Осталось попыток: {retries}")
    sub.get_style_context().add_class("pin-sub")
    box.pack_start(sub, False, False, 0)

    pin_buf = {"val": ""}
    display_box = Gtk.EventBox()
    display_box.get_style_context().add_class("pin-display")
    display_lbl = Gtk.Label(label="4–8 цифр")
    display_lbl.set_size_request(-1, 56)
    display_lbl.get_style_context().add_class("pin-display-empty")
    display_box.add(display_lbl)
    box.pack_start(display_box, False, False, 8)

    err = Gtk.Label(label="")
    err.get_style_context().add_class("pin-err")
    box.pack_start(err, False, False, 0)

    def refresh_display():
        v = pin_buf["val"]
        ctx = display_lbl.get_style_context()
        if not v:
            display_lbl.set_text("4–8 цифр")
            ctx.add_class("pin-display-empty")
        else:
            display_lbl.set_text("•" * len(v))
            ctx.remove_class("pin-display-empty")

    def on_digit(d: str):
        if len(pin_buf["val"]) < 8:
            pin_buf["val"] += d
            err.set_text("")
            refresh_display()

    def on_backspace():
        if pin_buf["val"]:
            pin_buf["val"] = pin_buf["val"][:-1]
            refresh_display()

    def on_submit(_w=None):
        pin = pin_buf["val"].strip()
        if len(pin) < 4 or not pin.isdigit():
            err.set_text("PIN должен содержать 4–8 цифр")
            return
        err.set_text("Проверка PIN...")
        while Gtk.events_pending():
            Gtk.main_iteration()
        ok, msg = send_sim_pin(modem_path, sim_path, pin)
        if ok:
            unlocked["ok"] = True
            win.close()
        else:
            pin_buf["val"] = ""
            refresh_display()
            info = get_locked_modem()
            if info:
                sub.set_text(f"Осталось попыток: {info[2]}")
            err.set_text(msg)

    grid = Gtk.Grid(row_spacing=12, column_spacing=12)
    grid.set_row_homogeneous(True)
    grid.set_column_homogeneous(True)
    keys = [
        ("1", 0, 0), ("2", 1, 0), ("3", 2, 0),
        ("4", 0, 1), ("5", 1, 1), ("6", 2, 1),
        ("7", 0, 2), ("8", 1, 2), ("9", 2, 2),
        ("⌫", 0, 3), ("0", 1, 3), ("OK", 2, 3),
    ]
    for label, col, row in keys:
        btn = Gtk.Button(label=label)
        btn.set_can_focus(False)
        btn.set_size_request(86, 68)
        if label == "OK":
            btn.get_style_context().add_class("pin-ok")
            btn.connect("clicked", on_submit)
        elif label == "⌫":
            btn.get_style_context().add_class("pin-key")
            btn.connect("clicked", lambda _b: on_backspace())
        else:
            btn.get_style_context().add_class("pin-key")
            btn.connect("clicked", lambda _b, d=label: on_digit(d))
        grid.attach(btn, col, row, 1, 1)
    box.pack_start(grid, True, True, 8)

    cancel = Gtk.Button(label="Позже")
    cancel.set_can_focus(False)
    cancel.get_style_context().add_class("pin-cancel")
    cancel.connect("clicked", lambda _b: win.close())
    box.pack_end(cancel, False, False, 0)

    def _poll_external_unlock():
        if get_locked_modem() is None:
            unlocked["ok"] = True
            win.close()
            return False
        return True

    GLib.timeout_add(1500, _poll_external_unlock)
    win.show_all()
    win.present()
    Gtk.main()
    return unlocked["ok"]


def show_pin_dialog(modem_path: str, sim_path: str, retries: int) -> bool:
    import gi
    try:
        gi.require_version("Gtk", "4.0")
        return show_pin_dialog_gtk4(modem_path, sim_path, retries)
    except Exception:
        return show_pin_dialog_gtk3(modem_path, sim_path, retries)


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


def is_screen_locked() -> bool:
    """Return True if Wild OS lock screen is currently active."""
    try:
        from gi.repository import Gio
        sbus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = sbus.call_sync(
            "org.gnome.ScreenSaver",
            "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver",
            "GetActive",
            None, None, Gio.DBusCallFlags.NONE, 2000, None,
        )
        return bool(res.unpack()[0])
    except Exception:
        return False


def main():
    # Wait for graphical Wayland socket + unlocked session + ModemManager startup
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
        # Ensure Wayland display is available and lock screen is unlocked before popping dialog
        if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
            xdg = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            if os.path.exists(os.path.join(xdg, "wayland-0")):
                os.environ["WAYLAND_DISPLAY"] = "wayland-0"
                os.environ["XDG_RUNTIME_DIR"] = xdg
                # Give compositor/wild-shell 2s to finish initial startup
                time.sleep(2.0)
            else:
                time.sleep(2.0)
                continue
        if is_screen_locked():
            # Wait cleanly until the user unlocks the phone so the PIN prompt appears on top!
            time.sleep(1.5)
            continue
        try:
            ok = show_pin_dialog(mpath, sim_path, retries)
            if not ok:
                prompted_sim = sim_path
        except Exception as e:
            print(f"[begonia-sim-pin] UI error: {e}", flush=True)
            time.sleep(3.0)
            continue
        time.sleep(3.0)


if __name__ == "__main__":
    main()
