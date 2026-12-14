"""The part that runs with your desktop session (started by autostart or systemd).

It starts the driver and starts it again if it crashes, tells it which app is focused, and shows the
tray icon, battery warnings and the popup for key group / wheel mode changes. It uses no GUI toolkit;
the settings window is a separate program that only runs while it is open.
"""
import logging
import shutil
import sys
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .. import config  # noqa: E402
from .battery import BatteryWatch  # noqa: E402
from .focus import detect  # noqa: E402

log = logging.getLogger("xppen-bt-session")
APP_ID = "local.xppen_bt.Session"
HOME = Path(__file__).resolve().parents[2]   # the folder with driver.py, app.py and popup.qml
LOW_BATTERY = 15
SHORT_NAMES = {"remote": "Remote", "pen": "Tablet"}
FULL_NAMES = {"remote": "Shortcut Remote", "pen": "Tablet"}
DONT_RESTART = 0   # exit status of a driver that was asked to stop (any other status: start it again)


class Session(Gio.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.children = {}        # "driver" / "popup" -> Gio.Subprocess
        self.stopping = False
        self.app = ""
        self.recent_apps = []
        self.popup_id = 0         # notification being reused for the popup
        self.warned = set()

    def do_startup(self):
        Gio.Application.do_startup(self)
        self.hold()
        self.start_child("driver", [sys.executable, str(HOME / "driver.py")])
        self.monitors = [self.watch_file(config.CONFIG_FILE, self.settings_changed),
                         self.watch_file(config.POPUP_FILE, self.show_popup)]
        self.settings_changed()
        try:
            from .tray import Tray
            self.tray = Tray(self)
        except (GLib.Error, ValueError) as e:
            self.tray = None
            log.warning("no tray icon: %s", e)
        self.battery = BatteryWatch(self.battery_changed)
        watcher = detect(APP_ID)
        if watcher:
            watcher.start(self.focused)
            log.info("following the focused app on %s", watcher.name)
        else:
            log.info("can't see the focused app on this desktop, so per-app profiles are off")

    def do_activate(self):
        pass   # started a second time: the first one is already doing everything

    # ----- the driver and the popup run as child programs
    def start_child(self, name, command):
        if self.stopping:
            return
        try:
            child = Gio.Subprocess.new(command, Gio.SubprocessFlags.NONE)
        except GLib.Error as e:
            log.error("can't start %s: %s", name, e.message)
            return
        self.children[name] = child
        child.wait_async(None, self.child_ended, (name, command))
        if name == "driver":   # a new driver doesn't know the focused app yet
            GLib.timeout_add_seconds(1, lambda: self.focused(self.app) and False)

    def child_ended(self, child, _result, data):
        name, command = data
        if self.stopping or self.children.get(name) is not child:
            return
        del self.children[name]
        if child.get_if_exited() and child.get_exit_status() == DONT_RESTART:
            return
        log.warning("%s stopped; starting it again", name)
        GLib.timeout_add_seconds(2, lambda: self.start_child(name, command) and False)

    def stop_child(self, name):
        child = self.children.pop(name, None)
        if child:
            child.send_signal(15)

    def stop(self):
        """Quit from the tray: stop the driver and the popup, then this."""
        self.stopping = True
        for name in list(self.children):
            self.stop_child(name)
        self.release()

    def open_settings(self):
        Gio.Subprocess.new([sys.executable, str(HOME / "app.py")], Gio.SubprocessFlags.NONE)

    # ----- focus
    def focused(self, app):
        self.app = app
        config.send_command(f"focus:{app}")
        if app and app not in self.recent_apps:
            self.recent_apps = [app] + self.recent_apps[:19]
            config.write_json(config.RECENT_APPS_FILE, self.recent_apps)

    # ----- popup: a notification on any desktop, or the Quickshell popup if chosen and installed
    @staticmethod
    def watch_file(path, callback):
        path.parent.mkdir(parents=True, exist_ok=True)
        monitor = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        monitor.connect("changed", lambda _m, _f, _o, event: event != Gio.FileMonitorEvent.DELETED and callback())
        return monitor

    def settings_changed(self):
        try:
            self.settings = config.load()
        except ValueError:
            return
        wants_screen_popup = self.settings["popup"] == "screen" and shutil.which("qs")
        if wants_screen_popup and "popup" not in self.children:
            config.POPUP_FILE.touch()
            self.start_child("popup", ["qs", "-p", str(HOME / "popup.qml")])
        elif not wants_screen_popup:
            self.stop_child("popup")

    def show_popup(self):
        popup = config.read_json(config.POPUP_FILE, {})
        if self.settings["popup"] != "notification" or not popup.get("items"):
            return
        items, index = popup["items"], popup["index"]
        body = "   ".join(("● " if i == index else "○ ") + item for i, item in enumerate(items))
        self.popup_id = self.notify(f"{popup['title']}: {items[index]}", body, replaces=self.popup_id, seconds=1.5)

    def notify(self, summary, body, replaces=0, seconds=None):
        """Desktop notification (works with every notification daemon). Returns its id."""
        hints = {"transient": GLib.Variant("b", True)} if seconds else {}
        try:
            reply = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
                "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                "Notify", GLib.Variant("(susssasa{sv}i)", ("TuxP Driver", replaces, "input-tablet", summary, body,
                                                           [], hints, int(seconds * 1000) if seconds else -1)),
                GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 2000, None)
            return reply.unpack()[0]
        except GLib.Error as e:
            log.debug("no notification: %s", e.message)
            return 0

    # ----- tray tooltip and battery
    def summary(self):
        state = config.read_json(config.STATE_FILE, {})
        text = (f"{state.get('profile', '?')} · {state.get('group_name', '')} · wheel: {state.get('wheel_name', '')}"
                if state else "Driver not running")
        battery = [f"{SHORT_NAMES[k]} {self.battery.text(k)}" for k in SHORT_NAMES if self.battery.text(k)]
        return text + ("\nBattery: " + ", ".join(battery) if battery else "")

    def battery_changed(self):
        if self.tray:
            self.tray.tooltip_changed()
        for kind, (percent, charging, _) in self.battery.levels.items():
            if percent <= LOW_BATTERY and not charging and kind not in self.warned:
                self.warned.add(kind)
                self.notify(f"{FULL_NAMES[kind]} battery low", f"{percent}% left. Charge it soon.")
            elif percent > LOW_BATTERY + 5 or charging:
                self.warned.discard(kind)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    return Session().run([sys.argv[0]])
