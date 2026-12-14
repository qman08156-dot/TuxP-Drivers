"""The settings page: driver status, the popup, and button detection."""
from gi.repository import Adw, Gtk

from .. import config
from .app import has_screen_popup
from .editor import combo_label

POPUP_STYLES = [("notification", "Notification"), ("screen", "On-screen popup (Quickshell)"), ("off", "Off")]


class SettingsPage(Adw.PreferencesPage):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.detecting = None

        driver = Adw.PreferencesGroup(title="Driver")
        self.driver_row = Adw.ActionRow(title="Background driver")
        restart = Gtk.Button(label="Restart", valign=Gtk.Align.CENTER)
        restart.connect("clicked", self.restart)
        self.driver_row.add_suffix(restart)
        driver.add(self.driver_row)

        styles = [s for s in POPUP_STYLES if s[0] != "screen" or has_screen_popup()]
        popup = Adw.ComboRow(title="When the key group or wheel mode changes, show",
                             model=Gtk.StringList.new([label for _, label in styles]))
        current = [key for key, _ in styles]
        popup.set_selected(current.index(window.settings["popup"]) if window.settings["popup"] in current else 0)
        popup.connect("notify::selected", lambda row, _: (window.settings.update(popup=current[row.get_selected()]),
                                                          window.changed()))
        driver.add(popup)
        self.add(driver)

        detect = Adw.PreferencesGroup(title="Button detection",
                                      description="Only needed if a button does nothing: click Detect, then press it.")
        self.signal_rows = {}
        for button in config.BUTTONS:
            row = Adw.ActionRow(title=config.TITLES.get(button, button))
            find = Gtk.Button(label="Detect", valign=Gtk.Align.CENTER)
            find.connect("clicked", lambda _b, button=button: self.detect(button))
            row.add_suffix(find)
            detect.add(row)
            self.signal_rows[button] = row
        self.add(detect)
        self.show_signals()

    def show_signals(self):
        for button, row in self.signal_rows.items():
            signal = self.window.settings["firmware_keys"].get(button, "")
            row.set_subtitle(f"sends {combo_label(signal)}" if signal else "not set")

    def show_status(self, state):
        self.driver_row.set_subtitle("Running" if state else "Not running (start “TuxP Driver session”)")

    def restart(self, *_):
        if config.send_command("restart"):
            self.window.toast("Restarting the driver…")
        else:
            self.window.toast("The driver isn't running")

    def detect(self, button):
        self.detecting = button
        self.window.toast(f"Press “{config.TITLES.get(button, button)}” on the remote now…")

    def remote_pressed(self, signal):
        """Called for every press on the remote. Returns True if it was used for detection."""
        if not self.detecting:
            return False
        button, self.detecting = self.detecting, None
        keys = self.window.settings["firmware_keys"]
        for other in [b for b, s in keys.items() if s == signal and b != button]:
            keys[other] = ""   # one combo can only belong to one button
        keys[button] = signal
        self.window.changed()
        self.show_signals()
        self.window.toast(f"{config.TITLES.get(button, button)} sends {combo_label(signal)}. Saved.")
        return True
