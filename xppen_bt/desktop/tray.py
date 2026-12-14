"""Tray icon (StatusNotifierItem), with its menu served by libdbusmenu.

GTK 4 has no tray support, so the icon is published on D-Bus by hand; it is a handful of properties.
"""
import os

import gi

gi.require_version("Dbusmenu", "0.4")
from gi.repository import Dbusmenu, Gio, GLib  # noqa: E402

from .. import config  # noqa: E402

ITEM_XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewToolTip"/>
</interface></node>"""


class Tray:
    def __init__(self, app):
        self.app = app
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.menu = Dbusmenu.Server.new("/MenuBar")
        self.menu.set_root(self.build_menu())
        info = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
        self.bus.register_object("/StatusNotifierItem", info, self.method_called, self.property_asked, None)
        Gio.bus_own_name_on_connection(self.bus, self.name, Gio.BusNameOwnerFlags.NONE,
                                       lambda *_: self.register(), None)
        # The tray host may start after us, or restart: register again whenever it appears.
        Gio.bus_watch_name_on_connection(self.bus, "org.kde.StatusNotifierWatcher", Gio.BusNameWatcherFlags.NONE,
                                         lambda *_: self.register(), None)

    def build_menu(self):
        root = Dbusmenu.Menuitem.new()
        for label, action in (("Settings", self.app.open_settings), (None, None),
                              ("Next key group", lambda: config.send_command("group:next")),
                              ("Next wheel mode", lambda: config.send_command("wheel:next")), (None, None),
                              ("Quit (stops the driver)", self.app.stop)):
            item = Dbusmenu.Menuitem.new()
            if label is None:
                item.property_set("type", "separator")
            else:
                item.property_set("label", label)
                item.connect("item-activated", lambda _item, _time, action=action: action())
            root.child_append(item)
        return root

    def register(self):
        self.bus.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                      "RegisterStatusNotifierItem", GLib.Variant("(s)", (self.name,)), None,
                      Gio.DBusCallFlags.NONE, -1, None, None)

    def property_asked(self, _bus, _sender, _path, _interface, name):
        return {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", "xppen-bt"),
            "Title": GLib.Variant("s", "TuxP Driver"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", "input-tablet"),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", ("input-tablet", [], "TuxP Driver", self.app.summary())),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", "/MenuBar"),
        }.get(name)

    def method_called(self, _bus, _sender, _path, _interface, method, args, invocation):
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(lambda: self.app.open_settings() and False)
        elif method == "Scroll":
            config.send_command("wheel:next" if args.unpack()[0] > 0 else "wheel:prev")
        invocation.return_value(None)

    def tooltip_changed(self):
        self.bus.emit_signal(None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewToolTip", None)
