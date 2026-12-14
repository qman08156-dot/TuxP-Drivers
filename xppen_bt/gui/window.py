"""The main window: devices on the left, one profile per app along the top, and the pages."""
import copy

from gi.repository import Adw, Gio, GLib, Gtk

from .. import config
from .app import APP_ID
from .pen_page import PenPage
from .remote_page import RemotePage
from .settings_page import SettingsPage

DEVICES = [("remote", "Shortcut Remote", "input-keyboard-symbolic"),
           ("pen", "Deco Pro MW (Gen 2)", "input-tablet-symbolic"),
           ("settings", "Settings", "emblem-system-symbolic")]


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="TuxP Driver", default_width=1180, default_height=820)
        self.app = app
        self.settings = config.load()
        self.state = config.read_json(config.STATE_FILE, {})
        self.last_press = (self.state.get("last") or {}).get("time")
        self.profile_index = 0
        self.group_index = 0
        self.save_id = 0

        self.device_list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.device_rows = {}
        for page, title, icon in DEVICES:
            row = Adw.ActionRow(title=title, activatable=True)
            row.add_prefix(Gtk.Image(icon_name=icon, pixel_size=22))
            row.page = page
            row.battery = Gtk.Box(spacing=4, visible=False, css_classes=["dim-label"])
            row.battery.icon, row.battery.label = Gtk.Image(), Gtk.Label(css_classes=["caption"])
            row.battery.append(row.battery.icon)
            row.battery.append(row.battery.label)
            row.add_suffix(row.battery)
            self.device_list.append(row)
            self.device_rows[page] = row
        self.device_list.connect("row-selected", lambda _list, row: row and self.show_page(row.page))
        sidebar = Adw.ToolbarView(content=self.device_list)
        sidebar.add_top_bar(Adw.HeaderBar(title_widget=Adw.WindowTitle(title="TuxP Driver", subtitle="Bluetooth")))

        self.profile_bar = Gtk.Box(css_classes=["linked"])
        self.profile_menu = Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text="Profile options",
                                           menu_model=Gio.Menu())
        self.profile_menu.get_menu_model().append("Delete this app profile", "win.delete-profile")
        delete = Gio.SimpleAction(name="delete-profile")
        delete.connect("activate", lambda *_: self.delete_profile())
        self.add_action(delete)
        header = Adw.HeaderBar(title_widget=self.profile_bar)
        header.pack_end(self.profile_menu)
        self.banner = Adw.Banner(title="The Shortcut Remote is asleep or off. Press any key on it to wake it.")
        self.status = Gtk.Label(css_classes=["dim-label", "caption"], margin_top=6, margin_bottom=6)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        content = Adw.ToolbarView(content=self.stack)
        content.add_top_bar(header)
        content.add_top_bar(self.banner)
        content.add_bottom_bar(self.status)

        self.toasts = Adw.ToastOverlay(child=Adw.OverlaySplitView(sidebar=sidebar, content=content,
                                                                  min_sidebar_width=230, max_sidebar_width=280))
        self.set_content(self.toasts)

        self.pages = {"remote": RemotePage(self), "pen": PenPage(self), "settings": SettingsPage(self)}
        for name, page in self.pages.items():
            self.stack.add_named(page, name)
        if self.settings["pen"]["screens"] != config.load()["pen"]["screens"]:
            self.changed()   # the pen page noted a new screen layout: save it for the driver
        self.show_profiles()
        self.device_list.select_row(self.device_rows["remote"])
        self.set_focus(self.device_rows["remote"])

        # The driver rewrites its state file on every change; follow it instead of polling.
        self.monitor = Gio.File.new_for_path(str(config.STATE_FILE)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.set_rate_limit(50)
        self.monitor.connect("changed", lambda *_: self.state_changed())
        self.state_changed()
        self.battery_changed()

    # ----- what is being edited
    def profile(self):
        return self.settings["profiles"][self.profile_index]

    def group(self):
        groups = self.profile()["groups"]
        self.group_index = min(self.group_index, len(groups) - 1)
        return groups[self.group_index]

    def wheel_mode(self):
        """The wheel mode in use (if this profile is the one in use), else the first one."""
        modes = self.profile()["wheel_modes"]
        if not modes:
            return None
        in_use = self.state.get("profile") == self.profile()["name"]
        return modes[(self.state.get("wheel", 0) if in_use else 0) % len(modes)]

    def own_keys(self, button):
        return self.settings["firmware_keys"].get(button, "")

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def changed(self):
        """Something was edited: redraw and save soon (the driver picks the file up by itself)."""
        self.pages["remote"].view.queue_draw()
        if self.save_id:
            GLib.source_remove(self.save_id)
        self.save_id = GLib.timeout_add(250, self.save_now)

    def save_now(self):
        self.save_id = 0
        config.save(self.settings)
        return False

    def show_page(self, name):
        self.stack.set_visible_child_name(name)
        self.banner.set_revealed(name == "remote" and not self.state.get("connected"))
        GLib.timeout_add(60, self.scroll_to_top)

    def scroll_to_top(self):
        page = self.stack.get_visible_child()
        if isinstance(page, Adw.PreferencesPage):
            page.scroll_to_top()
        else:
            page.get_vadjustment().set_value(0)
        return False

    # ----- profiles: "All apps" plus one per app, like the app list in XP-Pen's driver
    def show_profiles(self):
        while child := self.profile_bar.get_first_child():
            self.profile_bar.remove(child)
        first = None
        for i, profile in enumerate(self.settings["profiles"]):
            icon = app_icon(profile["apps"][0]) if i and profile.get("apps") else None
            box = Gtk.Box(spacing=6)
            box.append(Gtk.Image(gicon=icon) if icon else
                       Gtk.Image(icon_name="view-app-grid-symbolic" if i == 0 else "application-x-executable-symbolic"))
            box.append(Gtk.Label(label="All apps" if i == 0 else profile["name"]))
            button = Gtk.ToggleButton(child=box, active=i == self.profile_index, group=first)
            button.connect("toggled", lambda b, i=i: b.get_active() and self.pick_profile(i))
            self.profile_bar.append(button)
            first = first or button
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add an app")
        add.connect("clicked", lambda *_: self.add_profile())
        self.profile_bar.append(add)
        self.profile_menu.set_visible(self.profile_index > 0)
        self.pages["remote"].refresh()

    def pick_profile(self, index):
        if index != self.profile_index:
            self.profile_index, self.group_index = index, 0
            self.profile_menu.set_visible(index > 0)
            self.pages["remote"].refresh()

    def add_profile(self):
        taken = {a.lower() for p in self.settings["profiles"] for a in p.get("apps", [])}
        recent = config.read_json(config.RECENT_APPS_FILE, [])   # noted by the session as you switch apps
        classes = [app for app in recent if app.lower() not in taken and app != APP_ID]
        dialog = Adw.AlertDialog(heading="Add an app", body="The remote uses this profile whenever the app is "
                                                            "focused. It starts as a copy of “All apps”.")
        pick = Gtk.DropDown.new_from_strings(["Pick an app you used lately…"] + classes)
        entry = Gtk.Entry(placeholder_text="or type its window class, e.g. krita")
        pick.connect("notify::selected", lambda d, _: d.get_selected() and entry.set_text(classes[d.get_selected() - 1]))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(pick)
        box.append(entry)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("add", "Add")
        dialog.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def answered(_dialog, response):
            name = entry.get_text().strip()
            if response == "add" and name:
                profile = copy.deepcopy(self.settings["profiles"][0])
                profile.update(name=name, apps=[name])
                self.settings["profiles"].append(profile)
                self.profile_index, self.group_index = len(self.settings["profiles"]) - 1, 0
                self.changed()
                self.show_profiles()
        dialog.connect("response", answered)
        dialog.present(self)

    def delete_profile(self):
        if self.profile_index:
            del self.settings["profiles"][self.profile_index]
            self.profile_index = 0
            self.changed()
            self.show_profiles()

    # ----- following the driver
    def state_changed(self):
        old = self.state
        self.state = config.read_json(config.STATE_FILE, {})
        connected = bool(self.state.get("connected"))
        self.device_rows["remote"].set_subtitle("Connected" if connected else "Asleep / off")
        self.device_rows["pen"].set_subtitle("Connected" if self.state.get("pen") else "Off or not handled")
        size = self.state.get("pen_size_mm")
        if size and size != self.settings["pen"]["size_mm"]:
            self.settings["pen"]["size_mm"] = size
            self.changed()
        self.pages["settings"].show_status(self.state)
        self.banner.set_revealed(not connected and self.stack.get_visible_child_name() == "remote")
        st = self.state
        now = f"{st.get('profile', '?')} · {st.get('group_name', '')} · wheel: {st.get('wheel_name', '')}"
        app = f"   ·   focused app: {st['app']}" if st.get("app") else ""
        self.status.set_label(f"Now: {now}{app}" if st else "The driver isn't running")
        remote = self.pages["remote"]
        remote.show_status(connected, self.app.battery.text("remote"))
        last = self.state.get("last") or {}
        if last.get("time") != self.last_press:
            self.last_press = last.get("time")
            if not self.pages["settings"].remote_pressed(last.get("signal")) and last.get("button"):
                remote.view.light_up(last["button"])
        if (old.get("wheel"), old.get("profile")) != (self.state.get("wheel"), self.state.get("profile")):
            remote.refresh_modes()
        remote.view.queue_draw()

    def battery_changed(self):
        for kind in ("remote", "pen"):
            box = self.device_rows[kind].battery
            icon = self.app.battery.icon(kind)
            box.set_visible(icon is not None)
            if icon:
                box.icon.set_from_icon_name(icon)
                box.label.set_label(self.app.battery.text(kind).split()[0])
                box.set_tooltip_text("Battery " + self.app.battery.text(kind))
        self.pages["remote"].show_status(self.state.get("connected"), self.app.battery.text("remote"))


def app_icon(window_class):
    """Icon of the installed app that makes windows of this class, if one can be found."""
    for desktop_id in (window_class, window_class.lower()):
        info = Gio.DesktopAppInfo.new(desktop_id + ".desktop")
        if info and info.get_icon():
            return info.get_icon()
    for group in Gio.DesktopAppInfo.search(window_class):
        for desktop_id in group:
            info = Gio.DesktopAppInfo.new(desktop_id)
            if info and info.get_icon():
                return info.get_icon()
    return None
