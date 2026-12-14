"""Which app is focused, on as many desktops as possible (for per-app profiles).

Each watcher calls on_change(app_name) whenever focus moves; the name is the Wayland app id or the
X11 window class (e.g. "krita"). detect() picks the watcher for the running desktop:

  Hyprland, Sway / i3, niri   their own event sockets
  KDE Plasma (Wayland)        a small KWin script that reports back over D-Bus
  GNOME (Wayland)             the "Window Calls" extension, if installed
  any X11 desktop             xprop
"""
import json
import logging
import os
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

from gi.repository import Gio, GLib

log = logging.getLogger(__name__)


class Watcher:
    """Base: runs follow() in a thread, restarting it if it stops (e.g. the compositor restarted)."""
    name = "?"

    def start(self, on_change):
        self.on_change = on_change
        threading.Thread(target=self.keep_following, daemon=True).start()

    def keep_following(self):
        while True:
            try:
                self.follow()
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                log.debug("%s focus watcher: %s", self.name, e)
            time.sleep(3)

    def report(self, app):
        GLib.idle_add(self.on_change, app or "")


class Hyprland(Watcher):
    name = "Hyprland"

    def follow(self):
        base = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(str(base / ".socket2.sock"))
            now = subprocess.run(["hyprctl", "-j", "activewindow"], capture_output=True, text=True).stdout
            self.report((json.loads(now or "{}") or {}).get("class"))   # the app focused right now
            for line in sock.makefile(encoding="utf-8", errors="replace"):
                if line.startswith("activewindow>>"):
                    self.report(line[len("activewindow>>"):].split(",", 1)[0])


class I3(Watcher):
    """Sway and i3 share the i3 IPC protocol."""
    name = "Sway / i3"
    MAGIC = b"i3-ipc"

    def follow(self):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(os.environ.get("SWAYSOCK") or os.environ["I3SOCK"])
            payload = b'["window"]'
            sock.sendall(self.MAGIC + struct.pack("<II", len(payload), 2) + payload)   # 2 = subscribe
            stream = sock.makefile("rb")
            while header := stream.read(14):
                length, _kind = struct.unpack("<II", header[6:])
                event = json.loads(stream.read(length))
                if event.get("change") == "focus":
                    self.report(self.app_of(event.get("container") or {}))

    @staticmethod
    def app_of(container):
        return container.get("app_id") or (container.get("window_properties") or {}).get("class", "")


class Niri(Watcher):
    name = "niri"

    def follow(self):
        windows = {}
        with subprocess.Popen(["niri", "msg", "--json", "event-stream"], stdout=subprocess.PIPE, text=True) as niri:
            for line in niri.stdout:
                event = json.loads(line)
                if "WindowsChanged" in event:
                    windows = {w["id"]: w for w in event["WindowsChanged"]["windows"]}
                    focused = [w for w in windows.values() if w.get("is_focused")]
                    self.report(focused[0].get("app_id") if focused else "")
                elif "WindowOpenedOrChanged" in event:
                    window = event["WindowOpenedOrChanged"]["window"]
                    windows[window["id"]] = window
                    if window.get("is_focused"):
                        self.report(window.get("app_id"))
                elif "WindowFocusChanged" in event:
                    self.report((windows.get(event["WindowFocusChanged"]["id"]) or {}).get("app_id"))


class X11(Watcher):
    name = "X11"

    def follow(self):
        with subprocess.Popen(["xprop", "-root", "-spy", "_NET_ACTIVE_WINDOW"], stdout=subprocess.PIPE,
                              text=True) as spy:
            for line in spy.stdout:          # _NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007
                window = line.rsplit(" ", 1)[-1].strip()
                out = subprocess.run(["xprop", "-id", window, "WM_CLASS"], capture_output=True, text=True).stdout
                parts = out.split('"')       # WM_CLASS(STRING) = "krita", "krita"
                self.report(parts[3] if len(parts) > 3 else "")


class Plasma:
    """KDE Plasma: load a tiny KWin script that calls our Focus() D-Bus method on every focus change."""
    name = "KDE Plasma"
    SCRIPT = """
function send(w) { callDBus("%(bus)s", "/Focus", "%(bus)s.Focus", "Focus", w ? String(w.resourceClass) : ""); }
if (workspace.windowActivated) { workspace.windowActivated.connect(send); send(workspace.activeWindow); }
else { workspace.clientActivated.connect(send); send(workspace.activeClient); }
"""
    XML = '<node><interface name="%s.Focus"><method name="Focus"><arg type="s" direction="in"/></method></interface></node>'

    def __init__(self, bus_name):
        self.bus_name = bus_name

    def start(self, on_change):
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        info = Gio.DBusNodeInfo.new_for_xml(self.XML % self.bus_name).interfaces[0]
        bus.register_object("/Focus", info, lambda *a: (on_change(a[5].unpack()[0]), a[6].return_value(None)),
                            None, None)
        script = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "xppen-bt" / "kwin-focus.js"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(self.SCRIPT % {"bus": self.bus_name})
        kwin = Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.NONE, None, "org.kde.KWin", "/Scripting",
                                      "org.kde.kwin.Scripting", None)
        kwin.call_sync("unloadScript", GLib.Variant("(s)", ("xppen-bt-focus",)), Gio.DBusCallFlags.NONE, -1, None)
        script_id = kwin.call_sync("loadScript", GLib.Variant("(ss)", (str(script), "xppen-bt-focus")),
                                   Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
        for path in (f"/Scripting/Script{script_id}", f"/{script_id}"):   # Plasma 6, then Plasma 5
            try:
                bus.call_sync("org.kde.KWin", path, "org.kde.kwin.Script", "run", None, None,
                              Gio.DBusCallFlags.NONE, -1, None)
                return
            except GLib.Error:
                pass


class Gnome:
    """GNOME keeps focus private; the "Window Calls" extension makes it readable. Checked every second."""
    name = "GNOME (Window Calls extension)"

    def start(self, on_change):
        self.on_change = on_change
        self.last = None
        self.proxy = Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
                                                   "org.gnome.Shell", "/org/gnome/Shell/Extensions/Windows",
                                                   "org.gnome.Shell.Extensions.Windows", None)
        GLib.timeout_add_seconds(1, self.check)

    def check(self):
        try:
            windows = json.loads(self.proxy.call_sync("List", None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0])
        except (GLib.Error, ValueError):
            return True   # extension not installed (yet): keep trying quietly
        app = next((w.get("wm_class") or "" for w in windows if w.get("focus")), "")
        if app != self.last:
            self.last = app
            self.on_change(app)
        return True


def detect(bus_name):
    """The focus watcher for this desktop, or None if there isn't one."""
    env = os.environ
    desktop = env.get("XDG_CURRENT_DESKTOP", "").upper()
    if env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return Hyprland()
    if env.get("SWAYSOCK") or env.get("I3SOCK"):
        return I3()
    if env.get("NIRI_SOCKET"):
        return Niri()
    if env.get("WAYLAND_DISPLAY") and "KDE" in desktop:
        return Plasma(bus_name)
    if env.get("WAYLAND_DISPLAY") and "GNOME" in desktop:
        return Gnome()
    if env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        return X11()
    return None
