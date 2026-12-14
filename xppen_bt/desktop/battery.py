"""Battery level of the remote and the tablet.

Both send "02 f2 01 <percent> <charging>" every few seconds on XP-Pen's own Bluetooth service
(layout from the kernel's notes on the remote). This only listens; it never writes to the devices.
"""
import time

from gi.repository import Gio, GLib

STATUS_CHANNELS = ("00000002-0000-1000-8000-00805f9b34fb", "00000003-0000-1000-8000-00805f9b34fb")
BATTERY_REPORT = 0xF2
DEVICES = {"Shortcut Remote": "remote", "Deco Pro MW (Gen 2)": "pen"}


class BatteryWatch:
    def __init__(self, on_change):
        self.on_change = on_change
        self.levels = {}   # "remote" / "pen" -> (percent, charging, time of the report)
        try:
            self.bluez = Gio.DBusObjectManagerClient.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusObjectManagerClientFlags.NONE, "org.bluez", "/", None, None, None)
        except GLib.Error:
            self.bluez = None
            return
        self.bluez.connect("interface-proxy-properties-changed", self.properties_changed)
        self.listen()
        GLib.timeout_add_seconds(20, self.listen)

    def device_of(self, path):
        """"remote" or "pen" for anything under one of the two devices, else None."""
        device = self.bluez.get_interface(path.rsplit("/service", 1)[0], "org.bluez.Device1")
        name = device.get_cached_property("Alias") if device else None
        return DEVICES.get(name.unpack()) if name else None

    def listen(self):
        """Turn on the status reports (again after a reconnect)."""
        for obj in self.bluez.get_objects():
            channel = obj.get_interface("org.bluez.GattCharacteristic1")
            if not channel or channel.get_cached_property("UUID").unpack() not in STATUS_CHANNELS:
                continue
            kind = self.device_of(obj.get_object_path())
            stale = time.monotonic() - self.levels.get(kind, (0, False, 0))[2] > 30
            if kind and stale:
                channel.call("StartNotify", None, Gio.DBusCallFlags.NONE, 5000, None, None)
        for kind in [k for k, level in self.levels.items() if time.monotonic() - level[2] > 60]:
            del self.levels[kind]   # no report for a minute: the device is off
            self.on_change()
        return True

    def properties_changed(self, _manager, _obj, proxy, changed, _invalidated):
        if proxy.get_interface_name() != "org.bluez.GattCharacteristic1":
            return
        value = changed.unpack().get("Value")
        data = bytes(value) if value else b""
        if len(data) < 5 or data[:2] != bytes([0x02, BATTERY_REPORT]) or data[3] > 100:
            return
        kind = self.device_of(proxy.get_object_path())
        if kind:
            old = self.levels.get(kind)
            self.levels[kind] = (data[3], bool(data[4]), time.monotonic())
            if not old or old[:2] != self.levels[kind][:2]:
                self.on_change()

    def text(self, kind):
        if kind not in self.levels:
            return ""
        percent, charging, _ = self.levels[kind]
        return f"{percent}%" + (" (charging)" if charging else "")

    def icon(self, kind):
        if kind not in self.levels:
            return None
        percent, charging, _ = self.levels[kind]
        step = round(percent, -1)
        if charging:
            return "battery-level-100-charged-symbolic" if step == 100 else f"battery-level-{step}-charging-symbolic"
        return f"battery-level-{step}-symbolic"
