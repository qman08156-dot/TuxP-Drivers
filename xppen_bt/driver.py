"""Background driver for the XP-Pen Shortcut Remote and tablet over Bluetooth.

Remote: the driver grabs it so its built-in keystrokes don't reach apps, works out which button was
pressed (decoder.py) and does what the settings say for that button in the focused app: press a
shortcut, click, scroll, run a command, or switch the key group / wheel mode.
Pen: the driver passes it through a virtual tablet with the pen settings applied (pen.py).

It only deals with devices; the desktop side (focused app, tray, popup) is session.py, which tells
the driver about focus changes through the command socket. Settings reload when the file changes.
"""
import asyncio
import fcntl
import logging
import os
import signal
import socket
import subprocess
import time
from pathlib import Path

from evdev import InputDevice, UInput, ecodes

from . import config, keys
from .decoder import COMBO_WINDOW, KeyDecoder, WheelButtonDetector
from .pen import PenMap, desktop_box

log = logging.getLogger("xppen-bt")
VENDOR = "28bd"
REMOTE_KEYBOARD = "Shortcut Remote Keyboard"   # input device carrying the remote's built-in keystrokes
REMOTE_RAW = "Shortcut Remote"                 # raw HID channel, where the wheel button shows up
MOUSE_BUTTONS = {"left": ecodes.BTN_LEFT, "right": ecodes.BTN_RIGHT, "middle": ecodes.BTN_MIDDLE,
                 "back": ecodes.BTN_SIDE, "forward": ecodes.BTN_EXTRA}
SCROLL = {"up": (ecodes.REL_WHEEL, 1), "down": (ecodes.REL_WHEEL, -1),
          "left": (ecodes.REL_HWHEEL, -1), "right": (ecodes.REL_HWHEEL, 1)}
HI_RES = {ecodes.REL_WHEEL: ecodes.REL_WHEEL_HI_RES, ecodes.REL_HWHEEL: ecodes.REL_HWHEEL_HI_RES}
# The mouse needs X/Y motion too, or desktops don't treat it as a mouse (mouse mode uses it as well).
POINTER_AXES = [ecodes.REL_X, ecodes.REL_Y, *HI_RES, *HI_RES.values()]
VIRTUAL_ID = {"vendor": 0x28BD, "version": 1}  # same vendor as the hardware, so the same udev rule applies


def xppen_inputs():
    """{name: /dev/input/eventN} of the connected XP-Pen input devices."""
    found = {}
    for device in Path("/sys/class/input").glob("event*/device"):
        try:
            if (device / "id/vendor").read_text().strip() == VENDOR:
                found[(device / "name").read_text().strip()] = f"/dev/input/{device.parent.name}"
        except OSError:
            pass
    return found


def find_raw(name):
    """/dev/hidrawN of the Bluetooth device with this name, or None."""
    for uevent in Path("/sys/class/hidraw").glob("hidraw*/device/uevent"):
        try:
            info = uevent.read_text()
        except OSError:
            continue
        if f"HID_NAME={name}\n" in info and "HID_ID=0005:" in info:   # 0005 = Bluetooth
            return f"/dev/{uevent.parent.parent.name}"
    return None


def is_pen(name):
    """The tablet's pen, e.g. "Deco Pro MW (Gen 2) Pen" (the remote has an unused "Pen" device too)."""
    return name.endswith(" Pen") and not name.startswith("Shortcut Remote")


class Driver:
    def __init__(self):
        try:
            self.settings = config.load()
        except ValueError as e:
            log.error("settings file is broken, using the defaults until it is fixed: %s", e)
            self.settings = config.load_defaults()
        self.settings_time = self.file_time()
        self.button_of = {}
        self.index_signals()
        self.keyboard = UInput({ecodes.EV_KEY: list(range(1, 249))}, name="xppen-bt keyboard",
                               product=0x7B01, **VIRTUAL_ID)
        self.mouse = UInput({ecodes.EV_KEY: list(MOUSE_BUTTONS.values()), ecodes.EV_REL: POINTER_AXES},
                            name="xppen-bt mouse", product=0x7B02, **VIRTUAL_ID)
        self.decoder = KeyDecoder(self.pressed, self.released)
        self.wheel_button = WheelButtonDetector(self.wheel_button_tapped)
        self.remote = None          # grabbed remote (InputDevice)
        self.raw = None             # file descriptor of the remote's raw channel
        self.pens = {}              # path -> task passing that pen through
        self.pen_size_mm = None     # size of the pen area, for the app's picture
        self.app = ""               # class of the focused window (told by the session)
        self.in_use = {}            # profile name -> [key group, wheel mode] in use
        self.last = {}
        self.unknown = []
        self.stop = None            # set to end run_forever()
        self.exit_status = 0        # 0 = stopped on purpose; anything else asks the session to start it again

    # ----- settings
    @staticmethod
    def file_time():
        try:
            return config.CONFIG_FILE.stat().st_mtime
        except FileNotFoundError:
            return 0

    def index_signals(self):
        self.button_of = {signal: button for button, signal in self.settings["firmware_keys"].items() if signal}

    async def watch_settings(self):
        while True:
            await asyncio.sleep(1)
            if self.file_time() != self.settings_time:
                self.settings_time = self.file_time()
                try:
                    self.settings = config.load()
                    self.index_signals()
                    log.info("settings reloaded")
                    self.write_state()
                except ValueError as e:
                    log.error("settings file is broken, keeping the old settings: %s", e)

    def profile(self):
        """Settings for the focused app, or the default profile."""
        app = self.app.lower()
        for profile in self.settings["profiles"][1:]:
            if app in (a.lower() for a in profile.get("apps", [])):
                return profile
        return self.settings["profiles"][0]

    def position(self, profile):
        """[key group, wheel mode] in use for this profile (each app remembers its own)."""
        return self.in_use.setdefault(profile["name"], [0, 0])

    def action_for(self, button):
        profile = self.profile()
        group, mode = self.position(profile)
        if button in ("WHEEL_CW", "WHEEL_CCW"):
            modes = profile["wheel_modes"]
            return modes[mode % len(modes)].get("cw" if button == "WHEEL_CW" else "ccw", "") if modes else ""
        if button == "WHEEL_BTN":
            return profile.get("wheel_button", "")
        groups = profile["groups"]
        return groups[group % len(groups)]["keys"].get(button) or groups[0]["keys"].get(button, "")

    # ----- finding devices (they come and go: Bluetooth sleeps and reconnects)
    async def watch_devices(self):
        while True:
            inputs = xppen_inputs()
            if self.remote is None and REMOTE_KEYBOARD in inputs:
                asyncio.create_task(self.read_remote(inputs[REMOTE_KEYBOARD]))
            if self.raw is None and (path := find_raw(REMOTE_RAW)):
                self.open_raw(path)
            if self.settings["pen"]["enabled"]:
                for name, path in inputs.items():
                    if is_pen(name) and path not in self.pens:
                        self.pens[path] = asyncio.create_task(self.pass_pen_through(path))
            else:
                for task in self.pens.values():
                    task.cancel()   # the desktop gets the pen directly again
            await asyncio.sleep(2)

    @staticmethod
    def safely(function, *args):
        """Run an event handler; a mistake in one event is logged instead of stopping the driver."""
        try:
            function(*args)
        except Exception:
            log.exception("error while handling an event")

    # ----- the remote
    async def read_remote(self, path):
        try:
            self.remote = InputDevice(path)
            self.remote.grab()
            log.info("remote connected (%s)", path)
            self.write_state()
            async for event in self.remote.async_read_loop():
                if event.type == ecodes.EV_KEY:
                    self.safely(self.key_event, event)
        except OSError as e:
            log.info("remote not available (%s)", e)
        finally:
            self.decoder.release_all()
            if self.remote:
                self.remote.close()
            self.remote = None
            self.write_state()

    def key_event(self, event):
        self.decoder.key(event.code, event.value, time.monotonic())
        if event.value == 1:  # finish the combo once all of its keys had time to arrive
            asyncio.get_running_loop().call_later(
                COMBO_WINDOW + 0.005, self.safely, lambda: self.decoder.tick(time.monotonic()))

    def open_raw(self, path):
        try:
            self.raw = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as e:
            log.warning("cannot read %s: %s", path, e)
            return
        asyncio.get_running_loop().add_reader(self.raw, self.read_raw)

    def read_raw(self):
        try:
            data = os.read(self.raw, 64)
        except BlockingIOError:
            return
        except OSError:
            asyncio.get_running_loop().remove_reader(self.raw)
            os.close(self.raw)
            self.raw = None
            return
        self.safely(self.wheel_button.report, data)

    # ----- the pen
    async def pass_pen_through(self, path):
        device = tablet = None
        try:
            device = InputDevice(path)
            tablet = UInput.from_device(device, name="xppen-bt pen", product=0x7B03,
                                        input_props=device.input_props(), **VIRTUAL_ID)
            device.grab()
            log.info("pen connected (%s)", device.name)
            self.write_state()
            pen = PenState(device)
            self.pen_size_mm = pen.size_mm()
            async for event in device.async_read_loop():
                self.safely(self.pen_event, pen, event, tablet)
        except OSError as e:
            log.info("pen not available (%s)", e)
        finally:
            for thing in (device, tablet):
                if thing:
                    thing.close()
            self.pens.pop(path, None)
            self.write_state()

    def pen_event(self, pen, event, tablet):
        settings = self.settings["pen"]
        if pen.settings is not settings:       # settings changed: work out the mapping again
            pen.remap(settings)
        if settings["relative"]:
            self.pen_as_mouse(pen, event)
            return
        kind, code, value = event.type, event.code, event.value
        if kind == ecodes.EV_ABS:
            if code in (ecodes.ABS_X, ecodes.ABS_Y):
                value = pen.map.position(0 if code == ecodes.ABS_X else 1, value)
            elif code == ecodes.ABS_PRESSURE:
                value = pen.map.pressure(value)
            elif code in (ecodes.ABS_TILT_X, ecodes.ABS_TILT_Y) and settings["left_handed"]:
                value = -value
        tablet.write(kind, code, value)

    def pen_as_mouse(self, pen, event):
        """Mouse mode: the pen moves the pointer like a mouse; the tip clicks, the button right-clicks."""
        kind, code, value = event.type, event.code, event.value
        if kind == ecodes.EV_ABS and code in (ecodes.ABS_X, ecodes.ABS_Y):
            axis = 0 if code == ecodes.ABS_X else 1
            if pen.last[axis] is not None:
                pen.moved[axis] += (value - pen.last[axis]) * pen.pixels_per_unit
                step = int(pen.moved[axis])
                if step:
                    self.mouse.write(ecodes.EV_REL, ecodes.REL_X if axis == 0 else ecodes.REL_Y, step)
                    pen.moved[axis] -= step
            pen.last[axis] = value
        elif kind == ecodes.EV_KEY and code in (ecodes.BTN_TOUCH, ecodes.BTN_STYLUS):
            self.mouse.write(ecodes.EV_KEY, ecodes.BTN_LEFT if code == ecodes.BTN_TOUCH else ecodes.BTN_RIGHT, value)
        elif kind == ecodes.EV_KEY and code == ecodes.BTN_TOOL_PEN:
            pen.last = [None, None]   # the pen came near or left: don't jump
        elif kind == ecodes.EV_SYN:
            self.mouse.syn()

    # ----- buttons -> actions
    def pressed(self, press):
        button = self.button_of.get(press.signal) or self.button_of.get(press.signal_with_held)
        self.remember(button, press.signal)
        action = self.action_for(button) if button else ""
        press.release = self.run(action, press.keys)

    def released(self, press):
        if press.release:
            press.release()

    def wheel_button_tapped(self):
        button = self.button_of.get(config.WHEEL_BUTTON_SIGNAL)
        self.remember(button, config.WHEEL_BUTTON_SIGNAL)
        if button and (release := self.run(self.action_for(button), set())):
            release()

    def run(self, action, own_keys):
        """Do an action. Returns a function that ends it (lets go of held keys), or None."""
        kind, _, value = action.partition(":")
        try:
            if not action:
                return self.hold(self.keyboard, keys.order(own_keys))
            if kind == "key":
                return self.hold(self.keyboard, keys.parse(value))
            if kind == "click":
                return self.hold(self.mouse, [MOUSE_BUTTONS[value]])
            if kind == "scroll":
                axis, step = SCROLL[value]
                self.mouse.write(ecodes.EV_REL, axis, step)
                self.mouse.write(ecodes.EV_REL, HI_RES[axis], step * 120)
                self.mouse.syn()
            elif kind == "cmd":
                subprocess.Popen(value, shell=True, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif kind in ("group", "wheel"):
                self.switch(kind, value)
        except (KeyError, ValueError) as e:
            log.warning("can't do %r: %s", action, e)
        return None

    @staticmethod
    def hold(device, codes):
        for c in codes:
            device.write(ecodes.EV_KEY, c, 1)
            device.syn()

        def let_go():
            for c in reversed(codes):
                device.write(ecodes.EV_KEY, c, 0)
                device.syn()
        return let_go

    def switch(self, kind, value):
        """Change the key group or wheel mode: "next", "prev" or a number (1 = first)."""
        profile = self.profile()
        position = self.position(profile)
        slot, items = (0, profile["groups"]) if kind == "group" else (1, profile["wheel_modes"])
        if not items:
            return
        if value == "next":
            position[slot] += 1
        elif value == "prev":
            position[slot] -= 1
        else:
            position[slot] = int(value) - 1
        position[slot] %= len(items)
        if self.settings["popup"] != "off":
            config.show_popup("Key group" if kind == "group" else "Wheel", [i["name"] for i in items], position[slot])
        self.write_state()

    # ----- telling the session and the app what happens
    def remember(self, button, signal):
        self.last = {"button": button, "signal": signal, "time": time.time()}
        if button is None and signal not in self.unknown:
            self.unknown.append(signal)
            log.info("the remote sent %s, which no button is set to", signal)
        self.write_state()

    def write_state(self):
        profile = self.profile()
        group, mode = self.position(profile)
        groups, modes = profile["groups"], profile["wheel_modes"]
        config.write_json(config.STATE_FILE, {
            "connected": self.remote is not None,
            "pen": bool(self.pens),
            "pen_size_mm": self.pen_size_mm,
            "profile": profile["name"],
            "app": self.app,
            "group": group,
            "group_name": groups[group % len(groups)]["name"] if groups else "",
            "wheel": mode,
            "wheel_name": modes[mode % len(modes)]["name"] if modes else "",
            "last": self.last,
            "unknown": self.unknown[-10:],
        })

    # ----- commands from the session / tray / app: "group:next", "wheel:2", "focus:krita", "restart"
    def command(self, text):
        kind, _, value = text.strip().partition(":")
        if kind in ("group", "wheel"):
            self.switch(kind, value)
        elif kind == "restart":
            self.exit_status = 3
            self.stop.set()
        elif kind == "focus" and value != self.app:
            self.app = value
            self.write_state()

    async def listen_for_commands(self):
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        config.CONTROL_SOCKET.unlink(missing_ok=True)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.bind(str(config.CONTROL_SOCKET))
        sock.setblocking(False)
        asyncio.get_running_loop().add_reader(sock, self.read_command, sock)

    def read_command(self, sock):
        try:
            text = sock.recv(256).decode(errors="replace")
        except OSError:
            return
        self.safely(self.command, text)

    # ----- start / stop
    async def run_forever(self):
        self.stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stop.set)
        await self.listen_for_commands()
        self.write_state()
        tasks = [asyncio.create_task(self.watch_devices()), asyncio.create_task(self.watch_settings())]
        await self.stop.wait()
        for task in tasks + list(self.pens.values()):
            task.cancel()
        self.decoder.release_all()
        self.keyboard.close()
        self.mouse.close()


class PenState:
    """What the driver keeps per pen: its mapping, and the last position for mouse mode."""

    def __init__(self, device):
        self.device = device
        self.settings = None
        self.map = None
        self.last = [None, None]
        self.moved = [0.0, 0.0]
        self.pixels_per_unit = 0.0

    def size_mm(self):
        x, y = self.device.absinfo(ecodes.ABS_X), self.device.absinfo(ecodes.ABS_Y)
        if x.resolution and y.resolution:
            return [round((x.max - x.min) / x.resolution, 1), round((y.max - y.min) / y.resolution, 1)]
        return None

    def remap(self, settings):
        x, y, pressure = (self.device.absinfo(c) for c in (ecodes.ABS_X, ecodes.ABS_Y, ecodes.ABS_PRESSURE))
        settings["size_mm"] = self.size_mm() or settings["size_mm"]
        self.map = PenMap(settings, (x.min, x.max), (y.min, y.max), pressure.max)
        desktop = desktop_box(settings.get("screens"))
        self.pixels_per_unit = (desktop[2] if desktop else 1920) / (x.max - x.min)
        self.settings = settings


def main():
    """Run the driver; returns its exit status. Only one driver can run at a time."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(config.DRIVER_LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.info("the driver is already running")
        return 0
    driver = Driver()
    asyncio.run(driver.run_forever())
    return driver.exit_status
