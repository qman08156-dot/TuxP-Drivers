"""The Shortcut Remote page: a picture of the remote to click on, key groups and wheel modes."""
import math
import time

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from .. import config
from . import draw
from .editor import ActionEditor, describe

# Where things are on the remote (from XP-Pen's own layout file for it), in its own units.
BODY = (150, 46, 450, 256)
KEY_BOXES = {
    "K1": (337, 100, 52, 53), "K2": (397, 100, 52, 53), "K3": (456, 100, 52, 53), "K7": (516, 100, 52, 114),
    "K4": (337, 161, 52, 53), "K5": (397, 161, 52, 53), "K6": (456, 161, 52, 53),
    "K8": (337, 222, 52, 53), "K9": (397, 222, 111, 53), "K10": (516, 222, 52, 53),
}
WHEEL_CENTER, WHEEL_RADIUS = (246, 135), 65
LIGHT = (176, 68)
LABEL_SPOT = (246, 252)   # empty space under the wheel


def turn(point, quarter_turns):
    """Turn a point clockwise around the middle of the remote."""
    cx, cy = BODY[0] + BODY[2] / 2, BODY[1] + BODY[3] / 2
    dx, dy = point[0] - cx, point[1] - cy
    for _ in range(quarter_turns % 4):
        dx, dy = -dy, dx
    return cx + dx, cy + dy


def turn_box(box, quarter_turns):
    x, y, w, h = box
    corners = [turn(p, quarter_turns) for p in ((x, y), (x + w, y + h))]
    return (min(c[0] for c in corners), min(c[1] for c in corners),
            abs(corners[0][0] - corners[1][0]), abs(corners[0][1] - corners[1][1]))


class RemoteView(Gtk.DrawingArea):
    """Drawing of the remote. Shows what each key does, lights keys up when pressed, opens an editor on click."""

    def __init__(self, window):
        super().__init__(hexpand=True)
        self.window = window
        self.hover = None
        self.lit_until = {}
        self.set_draw_func(self.draw)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, x, y: self.open_editor(self.target_at(x, y), x, y))
        self.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self.set_hover(self.target_at(x, y)))
        motion.connect("leave", lambda _c: self.set_hover(None))
        self.add_controller(motion)
        self.popover = Gtk.Popover()
        self.popover.set_parent(self)
        self.connect("destroy", lambda *_: self.popover.unparent())
        self.fit_size()

    def quarter_turns(self):
        return self.window.settings.get("remote_rotation", 0) // 90

    def fit_size(self):
        upright = self.quarter_turns() % 2
        self.set_content_width(320 if upright else 520)   # smallest size; the picture grows with the window
        self.set_content_height(560 if upright else 300)
        self.queue_draw()

    def layout(self):
        """Body, keys, wheel centre, light and label spot after turning, plus the scale and offset to fit."""
        q = self.quarter_turns()
        body = turn_box(BODY, q)
        scale = min((self.get_width() - 24) / body[2], (self.get_height() - 24) / body[3])
        offset = ((self.get_width() - body[2] * scale) / 2 - body[0] * scale,
                  (self.get_height() - body[3] * scale) / 2 - body[1] * scale)
        return {"body": body, "keys": {k: turn_box(b, q) for k, b in KEY_BOXES.items()},
                "wheel": turn(WHEEL_CENTER, q), "light": turn(LIGHT, q), "label": turn(LABEL_SPOT, q),
                "scale": scale, "offset": offset}

    def target_at(self, x, y):
        lay = self.layout()
        px, py = (x - lay["offset"][0]) / lay["scale"], (y - lay["offset"][1]) / lay["scale"]
        for key, (kx, ky, kw, kh) in lay["keys"].items():
            if kx <= px <= kx + kw and ky <= py <= ky + kh:
                return key
        distance = math.hypot(px - lay["wheel"][0], py - lay["wheel"][1])
        return "WHEEL_BTN" if distance <= WHEEL_RADIUS * 0.4 else "WHEEL" if distance <= WHEEL_RADIUS else None

    def set_hover(self, target):
        if target != self.hover:
            self.hover = target
            self.queue_draw()

    def light_up(self, button):
        self.lit_until[button] = time.monotonic() + 0.35
        self.queue_draw()
        GLib.timeout_add(370, lambda: self.queue_draw() or False)

    def lit(self, button):
        return self.lit_until.get(button, 0) > time.monotonic()

    def draw(self, _area, cr, _width, _height):
        lay = self.layout()
        cr.translate(*lay["offset"])
        cr.scale(lay["scale"], lay["scale"])
        fg, accent, dark = draw.theme(self)
        colours = {"fg": fg, "accent": accent,
                   "body": (0.13, 0.13, 0.15) if dark else (0.96, 0.96, 0.97),
                   "key": (0.22, 0.22, 0.25) if dark else (1, 1, 1),
                   "ring": (0.2, 0.2, 0.23) if dark else (0.88, 0.88, 0.9)}
        self.draw_body(cr, lay, colours)
        self.draw_wheel(cr, lay, colours)
        self.draw_keys(cr, lay, colours)

    def fill(self, cr, colour, alpha=1.0, outline=0.0, fg=None):
        """Fill the current shape, then outline it in the text colour if asked."""
        cr.set_source_rgba(*colour, alpha)
        if not outline:
            cr.fill()
            return
        cr.fill_preserve()
        cr.set_source_rgba(*fg, outline)
        cr.set_line_width(1.2)
        cr.stroke()

    def draw_body(self, cr, lay, c):
        draw.rounded_rect(cr, *lay["body"], 38)
        self.fill(cr, c["body"], outline=0.18, fg=c["fg"])
        cr.arc(*lay["light"], 4, 0, 2 * math.pi)
        self.fill(cr, (0.25, 0.55, 1) if self.window.state.get("connected") else c["fg"],
                  1 if self.window.state.get("connected") else 0.2)

    def draw_wheel(self, cr, lay, c):
        win = self.window
        (cx, cy), r = lay["wheel"], WHEEL_RADIUS
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        self.fill(cr, c["ring"])
        turning = self.lit("WHEEL_CW") or self.lit("WHEEL_CCW")
        if turning or self.hover == "WHEEL":
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            self.fill(cr, c["accent"], 0.55 if turning else 0.18)
        for i in range(48):   # grip lines
            a = i * math.pi / 24
            cr.move_to(cx + math.cos(a) * r * 0.8, cy + math.sin(a) * r * 0.8)
            cr.line_to(cx + math.cos(a) * r * 0.94, cy + math.sin(a) * r * 0.94)
        cr.set_source_rgba(*c["fg"], 0.22)
        cr.stroke()

        cr.arc(cx, cy, r * 0.4, 0, 2 * math.pi)   # the button in the middle
        if self.lit("WHEEL_BTN"):
            self.fill(cr, c["accent"], outline=0.25, fg=c["fg"])
        else:
            self.fill(cr, c["accent"] if self.hover == "WHEEL_BTN" else c["body"],
                      0.3 if self.hover == "WHEEL_BTN" else 1, outline=0.25, fg=c["fg"])
        draw.text(self, cr, describe(win.profile().get("wheel_button", ""), win.own_keys("WHEEL_BTN")),
                  cx - r * 0.38, cy, r * 0.76, 8.5, (*c["fg"], 0.85))

        mode = win.wheel_mode()
        if mode:   # name of the wheel mode in use, and what turning does
            upright = self.quarter_turns() % 2
            lx, ly = lay["label"]
            width = 92 if upright else 180
            cw = "↻ " + describe(mode.get("cw", ""), win.own_keys("WHEEL_CW"))
            ccw = "↺ " + describe(mode.get("ccw", ""), win.own_keys("WHEEL_CCW"))
            draw.text(self, cr, mode["name"], lx - width / 2, ly - (18 if upright else 10), width, 13,
                      (*c["fg"], 1), bold=True, lines=1)
            draw.text(self, cr, f"{cw}\n{ccw}" if upright else f"{cw}   {ccw}", lx - width / 2,
                      ly + (14 if upright else 10), width, 9.5, (*c["fg"], 0.6), lines=2 if upright else 1)

    def draw_keys(self, cr, lay, c):
        win = self.window
        group = win.group()["keys"]
        first_group = win.profile()["groups"][0]["keys"]
        for key, (x, y, w, h) in lay["keys"].items():
            action = group.get(key, "")
            borrowed = not action and group is not first_group and first_group.get(key, "")
            lit = self.lit(key)
            draw.rounded_rect(cr, x, y, w, h, 10)
            if lit:
                self.fill(cr, c["accent"], outline=0.16, fg=c["fg"])
            else:
                self.fill(cr, c["key"], outline=0.16, fg=c["fg"])
                if self.hover == key:
                    draw.rounded_rect(cr, x, y, w, h, 10)
                    self.fill(cr, c["accent"], 0.22)
            draw.text(self, cr, key, x + 5, y + 4, w - 10, 7, (*c["fg"], 0.45), lines=1, middle=False,
                      align=Pango.Alignment.LEFT)
            text_colour = (1, 1, 1, 1) if lit else (*c["fg"], 0.55 if borrowed else 0.95)
            draw.text(self, cr, describe(borrowed or action, win.own_keys(key)), x + 3, y + h / 2 + 4, w - 6, 9,
                      text_colour, bold=not borrowed, lines=3 if h > 60 else 2)

    def open_editor(self, target, x, y):
        if target is None:
            return
        win = self.window
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10,
                      margin_start=10, margin_end=10)

        def add_title(title, subtitle):
            box.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
            box.append(Gtk.Label(label=subtitle, xalign=0, wrap=True, max_width_chars=36,
                                 css_classes=["dim-label", "caption"]))

        def editor(action, store):
            box.append(ActionEditor(win.toast, action, lambda new: (store(new), win.changed()), vertical=True))

        if target in KEY_BOXES:
            group = win.group()
            note = "" if group is win.profile()["groups"][0] else " Left on it, it does what Group 1 says."
            add_title(f"{target} · {group['name']}", f"Remote's own key: {describe('', win.own_keys(target))}.{note}")
            editor(group["keys"].get(target, ""),
                   lambda new: group["keys"].update({target: new}) if new else group["keys"].pop(target, None))
        elif target == "WHEEL_BTN":
            profile = win.profile()
            add_title("Wheel button", "The button in the middle of the wheel.")
            editor(profile.get("wheel_button", ""), lambda new: profile.update(wheel_button=new))
        else:
            mode = win.wheel_mode()
            if not mode:
                return
            add_title(f"Wheel mode: {mode['name']}", "The mode in use now. All modes are listed below.")
            for field, title in (("cw", "Turn clockwise ↻"), ("ccw", "Turn counter-clockwise ↺")):
                box.append(Gtk.Label(label=title, xalign=0))
                editor(mode.get(field, ""), lambda new, field=field: mode.update({field: new}))
        self.popover.set_child(box)
        self.popover.set_pointing_to(Gdk.Rectangle(int(x), int(y), 1, 1))
        self.popover.popup()


class RemotePage(Gtk.ScrolledWindow):
    def __init__(self, window):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.window = window
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=20, margin_bottom=24,
                       margin_start=24, margin_end=24)

        header = Gtk.Box(spacing=8)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        titles.append(Gtk.Label(label="Shortcut Remote", xalign=0, css_classes=["title-2"]))
        self.status = Gtk.Label(xalign=0, css_classes=["dim-label"])
        titles.append(self.status)
        header.append(titles)
        self.groups = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        header.append(self.groups)
        self.add_group = self.icon_button(header, "list-add-symbolic", "Add a key group", self.new_group)
        self.group_menu = Gtk.MenuButton(icon_name="document-edit-symbolic", valign=Gtk.Align.CENTER,
                                         tooltip_text="Rename or delete this group", css_classes=["flat"])
        header.append(self.group_menu)
        self.icon_button(header, "object-rotate-right-symbolic", "Turn the picture to match your desk", self.rotate)
        page.append(header)

        frame = Gtk.Frame(css_classes=["card"])
        self.view = RemoteView(window)
        frame.set_child(self.view)
        page.append(frame)
        page.append(Gtk.Label(label="Click a key or the wheel to change what it does. Keys light up when pressed.",
                              css_classes=["dim-label"]))
        self.modes = Adw.PreferencesGroup(title="Wheel modes",
                                          description="The wheel button switches between these.")
        self.icon_button(None, "list-add-symbolic", "Add a wheel mode", self.new_mode, group=self.modes)
        self.mode_rows = []
        page.append(self.modes)
        self.set_child(Gtk.Viewport(child=Adw.Clamp(maximum_size=980, child=page), scroll_to_focus=False))

    @staticmethod
    def icon_button(parent, icon, tip, callback, group=None):
        button = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER, css_classes=["flat"])
        button.connect("clicked", lambda *_: callback())
        if group:
            group.set_header_suffix(button)
        else:
            parent.append(button)
        return button

    def refresh(self):
        """Rebuild everything that depends on the profile and group being edited."""
        win = self.window
        groups = win.profile()["groups"]
        while child := self.groups.get_first_child():
            self.groups.remove(child)
        first = None
        for i, group in enumerate(groups):
            toggle = Gtk.ToggleButton(label=group["name"] or f"Group {i + 1}", active=i == win.group_index, group=first)
            toggle.connect("toggled", lambda b, i=i: b.get_active() and self.group_picked(i))
            self.groups.append(toggle)
            first = first or toggle
        self.add_group.set_sensitive(len(groups) < 4)
        self.group_menu.set_popover(self.group_popover())
        self.refresh_modes()
        self.view.queue_draw()

    def group_popover(self):
        group = self.window.group()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8,
                      margin_start=8, margin_end=8)
        box.append(Gtk.Label(label="Group name", xalign=0, css_classes=["heading"]))
        name = Gtk.Entry(text=group["name"])
        name.connect("changed", lambda e: (group.update(name=e.get_text()), self.window.changed()))
        box.append(name)
        delete = Gtk.Button(label="Delete group", css_classes=["destructive-action"],
                            sensitive=len(self.window.profile()["groups"]) > 1)
        delete.connect("clicked", lambda *_: self.delete_group())
        box.append(delete)
        popover = Gtk.Popover(child=box)
        popover.connect("closed", lambda *_: GLib.idle_add(lambda: self.refresh() and False))
        return popover

    def refresh_modes(self):
        win = self.window
        for row in self.mode_rows:
            self.modes.remove(row)
        modes = win.profile()["wheel_modes"]
        active = win.wheel_mode()
        self.mode_rows = []
        for i, mode in enumerate(modes):
            row = Adw.ExpanderRow(title=mode["name"] or f"Mode {i + 1}",
                                  subtitle=f"↻ {describe(mode.get('cw', ''), win.own_keys('WHEEL_CW'))}   "
                                           f"↺ {describe(mode.get('ccw', ''), win.own_keys('WHEEL_CCW'))}")
            if mode is active:
                row.add_suffix(Gtk.Label(label="In use", css_classes=["accent", "caption-heading"]))
            name = Adw.EntryRow(title="Name (shown in the popup)", text=mode["name"])
            name.connect("changed", lambda r, mode=mode: (mode.update(name=r.get_text()), win.changed()))
            row.add_row(name)
            for field, title in (("cw", "Turn clockwise ↻"), ("ccw", "Turn counter-clockwise ↺")):
                editor_row = Adw.ActionRow(title=title)
                editor_row.add_suffix(ActionEditor(win.toast, mode.get(field, ""), lambda new, mode=mode, field=field:
                                                   (mode.update({field: new}), win.changed())))
                row.add_row(editor_row)
            if len(modes) > 1:
                remove_row = Adw.ActionRow(title="Remove this mode")
                remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                    css_classes=["flat", "error"])
                remove.connect("clicked", lambda *_, i=i: self.delete_mode(i))
                remove_row.add_suffix(remove)
                row.add_row(remove_row)
            self.modes.add(row)
            self.mode_rows.append(row)

    # ----- changes
    def group_picked(self, index):
        if index != self.window.group_index:
            self.window.group_index = index
            GLib.idle_add(lambda: self.refresh() and False)

    def new_group(self):
        groups = self.window.profile()["groups"]
        groups.append({"name": f"Group {len(groups) + 1}", "keys": {}})
        self.window.group_index = len(groups) - 1
        self.window.changed()
        self.refresh()

    def delete_group(self):
        del self.window.profile()["groups"][self.window.group_index]
        self.window.group_index = 0
        self.group_menu.popdown()
        self.window.changed()

    def new_mode(self):
        modes = self.window.profile()["wheel_modes"]
        modes.append({"name": f"Mode {len(modes) + 1}", "cw": "", "ccw": ""})
        self.window.changed()
        self.refresh_modes()

    def delete_mode(self, index):
        del self.window.profile()["wheel_modes"][index]
        self.window.changed()
        GLib.idle_add(lambda: self.refresh_modes() and False)

    def rotate(self):
        settings = self.window.settings
        settings["remote_rotation"] = (settings.get("remote_rotation", 0) + 90) % 360
        self.view.popover.popdown()
        self.view.fit_size()
        self.window.changed()

    def show_status(self, connected, battery):
        self.status.set_label(("Connected over Bluetooth" if connected else "Not connected") +
                              (f"  ·  Battery {battery}" if connected and battery else ""))
