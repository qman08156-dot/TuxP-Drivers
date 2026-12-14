"""Tests for the parts that need no devices.  Run:  python3 -m unittest discover tests"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evdev import ecodes as e

from xppen_bt import config, keys, pen
from xppen_bt.decoder import COMBO_WINDOW, KeyDecoder, WheelButtonDetector


class Keys(unittest.TestCase):
    def test_parse_and_name(self):
        self.assertEqual(keys.parse("ctrl+shift+z"), [e.KEY_LEFTCTRL, e.KEY_LEFTSHIFT, e.KEY_Z])
        self.assertEqual(keys.signature({e.KEY_Z, e.KEY_LEFTSHIFT, e.KEY_LEFTCTRL}), "leftctrl+leftshift+z")
        self.assertEqual(keys.short([e.KEY_Z, e.KEY_LEFTCTRL]), "ctrl+z")
        self.assertEqual(keys.name(e.BTN_LEFT), "btn_left")
        with self.assertRaises(ValueError):
            keys.parse("ctrl+nosuchkey")

    def test_firmware_keys_are_valid(self):
        for button, signal in config.FIRMWARE_KEYS.items():
            if signal != config.WHEEL_BUTTON_SIGNAL:
                self.assertEqual(keys.signature(keys.parse(signal)), signal, button)


class Decoder(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.decoder = KeyDecoder(lambda p: self.events.append(("down", p.signal, p.signal_with_held)),
                                  lambda p: self.events.append(("up", p.signal)))

    def feed(self, *steps):
        """steps: (time, key, value) or (time, "tick")."""
        for step in steps:
            if step[1] == "tick":
                self.decoder.tick(step[0])
            else:
                self.decoder.key(step[1], step[2], step[0])

    def test_combo_held_then_released(self):   # K1 held: Ctrl+O
        self.feed((0, e.KEY_LEFTCTRL, 1), (0, e.KEY_O, 1), (COMBO_WINDOW, "tick"), (1, e.KEY_O, 0), (1, e.KEY_LEFTCTRL, 0))
        self.assertEqual(self.events, [("down", "leftctrl+o", None), ("up", "leftctrl+o")])

    def test_quick_tap_before_window(self):    # wheel click: Ctrl+Keypad+ pressed and let go at once
        self.feed((0, e.KEY_LEFTCTRL, 1), (0, e.KEY_KPPLUS, 1), (0.01, e.KEY_KPPLUS, 0), (0.01, e.KEY_LEFTCTRL, 0))
        self.assertEqual(self.events, [("down", "leftctrl+kpplus", None), ("up", "leftctrl+kpplus")])

    def test_modifier_arriving_separately(self):
        self.feed((0, e.KEY_LEFTCTRL, 1), (0.01, e.KEY_S, 1), (0.05, "tick"))
        self.assertEqual(self.events, [("down", "leftctrl+s", None)])

    def test_button_while_ctrl_button_is_held(self):   # K5 (Ctrl) held, then K8 (Ctrl+Z)
        self.feed((0, e.KEY_LEFTCTRL, 1), (0.1, "tick"), (1, e.KEY_Z, 1), (1.1, "tick"), (2, e.KEY_Z, 0))
        self.assertEqual(self.events, [("down", "leftctrl", None), ("down", "z", "leftctrl+z"), ("up", "z")])

    def test_release_all(self):
        self.feed((0, e.KEY_SPACE, 1), (0.1, "tick"))
        self.decoder.release_all()
        self.assertEqual(self.events, [("down", "space", None), ("up", "space")])


class WheelButton(unittest.TestCase):
    def taps(self, reports):
        count = []
        detector = WheelButtonDetector(lambda: count.append(1))
        for report in reports:
            detector.report(bytes(report))
        return len(count)

    EMPTY = [6, 0, 0, 0, 0, 0, 0, 0]
    CTRL_O = [6, 1, 0x12, 0, 0, 0, 0, 0]

    def test_one_press_is_two_empty_reports(self):
        self.assertEqual(self.taps([self.EMPTY, self.EMPTY]), 1)

    def test_key_release_is_not_a_press(self):
        self.assertEqual(self.taps([self.CTRL_O, self.EMPTY]), 0)

    def test_fast_presses(self):
        self.assertEqual(self.taps([self.CTRL_O, self.EMPTY] + [self.EMPTY] * 6), 3)

    def test_other_reports_ignored(self):
        self.assertEqual(self.taps([[9, 0, 0, 0], [1, 0, 0]]), 0)


class Settings(unittest.TestCase):
    def test_upgrade_from_version_1_keeps_rotation_and_pen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps({"remote_rotation": 180, "pen": {"left_handed": True},
                                        "profiles": [{"name": "old"}], "signatures": {}}))
            with mock.patch.object(config, "CONFIG_FILE", path):
                settings = config.load()
            self.assertEqual(settings["remote_rotation"], 180)
            self.assertTrue(settings["pen"]["left_handed"])
            self.assertEqual(settings["pen"]["pressure_max"], 1.0)        # filled in from the defaults
            self.assertEqual(settings["profiles"], config.DEFAULTS["profiles"])
            self.assertEqual(settings["version"], config.VERSION)
            self.assertTrue((Path(folder) / "config.v1.json").exists())

    def test_upgrade_from_version_2_keeps_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps({"version": 2, "popup": True, "remote_rotation": 90,
                                        "profiles": [{"name": "Mine", "apps": [], "groups": [], "wheel_modes": []}]}))
            with mock.patch.object(config, "CONFIG_FILE", path):
                settings = config.load()
            self.assertEqual((settings["popup"], settings["remote_rotation"]), ("screen", 90))
            self.assertEqual(settings["profiles"][0]["name"], "Mine")
            self.assertTrue(settings["pen"]["enabled"])

    def test_default_shortcuts_are_valid(self):
        for profile in config.DEFAULTS["profiles"]:
            actions = [a for g in profile["groups"] for a in g["keys"].values()]
            actions += [m[d] for m in profile["wheel_modes"] for d in ("cw", "ccw")]
            for action in actions:
                if action.startswith("key:"):
                    keys.parse(action[4:])


class Pen(unittest.TestCase):
    SETTINGS = {"left_handed": False, "proportional": False, "relative": False, "pressure_min": 0.0,
                "pressure_max": 1.0, "size_mm": [160, 100], "output": "", "screens": []}

    def mapper(self, **changes):
        return pen.PenMap({**self.SETTINGS, **changes}, (0, 1000), (0, 1000), 1000)

    def test_plain_pass_through(self):
        m = self.mapper()
        self.assertEqual((m.position(0, 250), m.position(1, 1000), m.pressure(400)), (250, 1000, 400))

    def test_left_handed_turns_the_tablet(self):
        self.assertEqual(self.mapper(left_handed=True).position(0, 250), 750)

    def test_keep_proportions_trims_top_and_bottom(self):
        m = self.mapper(proportional=True, screens=[["A", 0, 0, 1600, 900]])
        self.assertEqual(m.position(0, 0), 0)            # full width is used
        self.assertEqual(m.position(1, 0), 0)            # above the used part: clamped to the top
        self.assertEqual(m.position(1, 500), 500)        # middle stays in the middle

    def test_one_screen_of_two(self):
        two = [["L", 0, 0, 1000, 1000], ["R", 1000, 0, 1000, 1000]]
        m = self.mapper(output="R", screens=two)
        self.assertEqual((m.position(0, 0), m.position(0, 1000)), (500, 1000))   # right half of the desktop

    def test_area_keeps_screen_shape(self):
        settings = {**self.SETTINGS, "proportional": True}
        x, y, w, h = pen.active_area(settings, (0, 0, 1920, 1080))
        self.assertAlmostEqual(w / h, 1920 / 1080)
        self.assertEqual((x, w), (0, 160))
        self.assertIsNone(pen.active_area(self.SETTINGS, (0, 0, 1920, 1080)))

    def test_pressure_range(self):
        m = self.mapper(pressure_min=0.1, pressure_max=0.5)
        self.assertEqual((m.pressure(50), m.pressure(300), m.pressure(900)), (0, 500, 1000))


class Focus(unittest.TestCase):
    def test_picks_the_desktop(self):
        from xppen_bt.desktop import focus
        cases = [({"HYPRLAND_INSTANCE_SIGNATURE": "x", "WAYLAND_DISPLAY": "w"}, focus.Hyprland),
                 ({"SWAYSOCK": "/s", "WAYLAND_DISPLAY": "w"}, focus.I3),
                 ({"NIRI_SOCKET": "/n", "WAYLAND_DISPLAY": "w"}, focus.Niri),
                 ({"XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "w"}, focus.Plasma),
                 ({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "WAYLAND_DISPLAY": "w"}, focus.Gnome),
                 ({"XDG_CURRENT_DESKTOP": "XFCE", "DISPLAY": ":0"}, focus.X11)]
        for env, kind in cases:
            with mock.patch.dict("os.environ", env, clear=True):
                self.assertIsInstance(focus.detect("bus.name"), kind, env)
        with mock.patch.dict("os.environ", {"WAYLAND_DISPLAY": "w"}, clear=True):
            self.assertIsNone(focus.detect("bus.name"))

    def test_sway_app_names(self):
        from xppen_bt.desktop.focus import I3
        self.assertEqual(I3.app_of({"app_id": "org.kde.krita"}), "org.kde.krita")
        self.assertEqual(I3.app_of({"app_id": None, "window_properties": {"class": "Gimp"}}), "Gimp")


if __name__ == "__main__":
    unittest.main()
