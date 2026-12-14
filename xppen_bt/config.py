"""Settings file, its defaults, and the small files the driver shares with the app and the popup."""
import copy
import json
import logging
import os
import socket
import time
from pathlib import Path

log = logging.getLogger(__name__)

CONFIG_DIR = Path.home() / ".config" / "xppen-bt"
CONFIG_FILE = CONFIG_DIR / "config.json"
HYPR_FILE = CONFIG_DIR / "hypr.lua"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "xppen-bt"
STATE_FILE = RUNTIME_DIR / "state.json"      # what the driver is doing now (read by the app)
POPUP_FILE = RUNTIME_DIR / "popup.json"        # last group / wheel mode change (read by the popup)
CONTROL_SOCKET = RUNTIME_DIR / "control.sock"  # commands for the driver, e.g. "wheel:next"
RECENT_APPS_FILE = RUNTIME_DIR / "apps.json"   # apps focused lately (offered when adding an app profile)
DRIVER_LOCK = RUNTIME_DIR / "driver.lock"      # only one driver at a time

VERSION = 3

KEYS = [f"K{i}" for i in range(1, 11)]
WHEEL = ["WHEEL_CW", "WHEEL_CCW", "WHEEL_BTN"]
BUTTONS = KEYS + WHEEL
TITLES = {"WHEEL_CW": "Wheel clockwise", "WHEEL_CCW": "Wheel counter-clockwise", "WHEEL_BTN": "Wheel button"}

# The wheel button sends a keyboard report with no key in it; the driver sees it on the raw channel.
WHEEL_BUTTON_SIGNAL = "hid:empty"

# What each control of the Shortcut Remote sends by itself over Bluetooth
# (from the kernel's notes on this remote, XPPen__ACK05.bpf.c, and checked on the device).
FIRMWARE_KEYS = {
    "K1": "leftctrl+o", "K2": "leftctrl+n", "K3": "f5", "K4": "leftshift", "K5": "leftctrl",
    "K6": "leftalt", "K7": "leftctrl+s", "K8": "leftctrl+z", "K9": "space", "K10": "leftctrl+leftshift+z",
    "WHEEL_CW": "leftctrl+kpplus", "WHEEL_CCW": "leftctrl+kpminus", "WHEEL_BTN": WHEEL_BUTTON_SIGNAL,
}

# Actions are "kind:value" text:
#   key:ctrl+z     press these keys (physical keys, so it follows your keyboard layout)
#   click:left     mouse button (left, right, middle, back, forward)
#   scroll:up      scroll (up, down, left, right)
#   group:next     key group (next, prev, or a number)
#   wheel:next     wheel mode (next, prev, or a number)
#   cmd:krita      run a command
#   none           do nothing
#   ""             send the remote's own keystroke
DEFAULTS = {
    "version": VERSION,
    "firmware_keys": FIRMWARE_KEYS,
    "popup": "notification",     # "notification" (any desktop), "screen" (Quickshell popup) or "off"
    "remote_rotation": 0,
    "pen": {
        "enabled": True,         # the driver passes the pen through with these settings applied
        "output": "",            # screen name, "" = all screens
        "screens": [],           # [name, x, y, width, height] of each screen, noted by the app
        "proportional": True,    # trim the tablet area to the screen's shape
        "left_handed": False,
        "relative": False,       # mouse mode
        "pressure_min": 0.0,
        "pressure_max": 1.0,
        "size_mm": [0, 0],       # remembered from the tablet for when it is off
    },
    "profiles": [
        {
            "name": "Default",
            "apps": [],
            "groups": [
                {"name": "Draw", "keys": {
                    "K1": "group:next", "K2": "key:b", "K3": "key:e", "K4": "key:shift", "K5": "key:ctrl",
                    "K6": "key:alt", "K7": "key:ctrl+s", "K8": "key:ctrl+z", "K9": "key:space",
                    "K10": "key:ctrl+shift+z"}},
                {"name": "Edit", "keys": {"K2": "key:ctrl+c", "K3": "key:ctrl+v", "K7": "key:ctrl+x"}},
            ],
            "wheel_button": "wheel:next",
            "wheel_modes": [
                {"name": "Zoom", "cw": "key:ctrl+kpplus", "ccw": "key:ctrl+kpminus"},
                {"name": "Brush size", "cw": "key:rightbrace", "ccw": "key:leftbrace"},
                {"name": "Scroll", "cw": "scroll:down", "ccw": "scroll:up"},
                {"name": "Rotate", "cw": "key:ctrl+rightbrace", "ccw": "key:ctrl+leftbrace"},
            ],
        }
    ],
}


def load_defaults():
    return copy.deepcopy(DEFAULTS)


def load():
    """Read the settings, filling in anything missing from the defaults. Raises ValueError on a broken file."""
    try:
        saved = json.loads(CONFIG_FILE.read_text())
    except FileNotFoundError:
        saved = {}
    saved = upgrade(saved)
    settings = copy.deepcopy(DEFAULTS)
    for key, value in saved.items():
        if isinstance(value, dict) and isinstance(settings.get(key), dict):
            settings[key].update(value)
        else:
            settings[key] = value
    return settings


def upgrade(saved):
    """Bring settings written by an older version up to date."""
    if saved and saved.get("version", 1) == 2:
        # Version 2 had an on/off popup (shown with Quickshell); version 3 also offers a notification.
        saved["popup"] = "screen" if saved.get("popup", True) else "off"
    if saved and saved.get("version", 1) < 2:
        # Version 1 stored shortcuts as US-layout symbols; version 2 stores physical keys.
        backup = CONFIG_FILE.with_suffix(".v1.json")
        backup.write_text(json.dumps(saved, indent=2))
        log.warning("settings from version 1 replaced by defaults; old file kept as %s", backup)
        saved = {k: saved[k] for k in ("remote_rotation", "pen") if k in saved}
    saved["version"] = VERSION
    return saved


def save(settings):
    write_json(CONFIG_FILE, settings, indent=2)


def write_json(path, data, indent=None):
    """Write a JSON file in one step, so readers never see half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=indent))
    tmp.replace(path)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def show_popup(title, items, index):
    """Ask the popup to show a list with one item highlighted.

    Written in place (not replaced) because the popup watches this exact file."""
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    POPUP_FILE.write_text(json.dumps({"title": title, "items": items, "index": index, "time": time.time()}))


def send_command(text):
    """Ask the running driver to do something, e.g. "wheel:next". Returns False if it isn't running."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(text.encode(), str(CONTROL_SOCKET))
        return True
    except OSError:
        return False
