"""The settings window. It runs only while open; the tray icon and driver live in the session."""
import shutil
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Adw  # noqa: E402

from ..desktop.battery import BatteryWatch  # noqa: E402

APP_ID = "local.xppen_bt.Driver"


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.window = None
        self.battery = None

    def do_activate(self):
        if self.window is None:
            from .window import Window
            self.battery = BatteryWatch(lambda: self.window and self.window.battery_changed())
            self.window = Window(self)
        self.window.present()


def has_screen_popup():
    """The on-screen popup needs Quickshell; without it the popup is a notification."""
    return shutil.which("qs") is not None


def main():
    page = sys.argv[sys.argv.index("--page") + 1] if "--page" in sys.argv else None
    app = App()
    if page:   # for testing: open on a given page
        app.connect_after("activate", lambda a: a.window.device_list.select_row(a.window.device_rows[page]))
    return app.run([sys.argv[0]])
