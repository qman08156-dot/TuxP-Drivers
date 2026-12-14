"""The tablet page: which screen and part of the tablet the pen uses, and how pressure feels.

The driver applies these itself (pen.py), so they work the same on every desktop."""
import math

from gi.repository import Adw, Gdk, Gtk, Pango

from .. import pen as pen_maths
from . import draw


def current_screens():
    """[name, x, y, width, height] of each screen, as GTK sees them (works on every desktop)."""
    monitors = Gdk.Display.get_default().get_monitors()
    screens = []
    for i in range(monitors.get_n_items()):
        monitor = monitors.get_item(i)
        box = monitor.get_geometry()
        screens.append([monitor.get_connector() or f"Screen {i + 1}", box.x, box.y, box.width, box.height])
    return screens


class WorkArea(Gtk.DrawingArea):
    """Screens on the left, the tablet on the right, with the mapped parts highlighted."""

    def __init__(self, page):
        super().__init__(content_width=560, content_height=220, hexpand=True)
        self.page = page
        self.set_draw_func(self.draw)

    def draw(self, _area, cr, width, height):
        fg, accent, _ = draw.theme(self)
        pen = self.page.pen
        pad, gap = 20, 50
        half = (width - 2 * pad - gap) / 2
        cr.translate(pad, 14)
        height -= 44
        screens = pen["screens"] or [["Screen", 0, 0, 1920, 1080]]

        def area(x, y, w, h, on, label):
            """A rounded box with a label; highlighted when the pen maps to it."""
            fill, line = ((*accent, 0.28), (*accent, 1)) if on else ((*fg, 0.05), (*fg, 0.25))
            draw.rounded_rect(cr, x, y, w, h, 6)
            cr.set_source_rgba(*fill)
            cr.fill_preserve()
            cr.set_source_rgba(*line)
            cr.set_line_width(1.5)
            cr.stroke()
            draw.text(self, cr, label, x, y + h / 2, w, 12, (*fg, 1), lines=1)

        x0, y0 = min(s[1] for s in screens), min(s[2] for s in screens)
        total_w = max(s[1] + s[3] for s in screens) - x0
        total_h = max(s[2] + s[4] for s in screens) - y0
        scale = min(half / total_w, height / total_h)
        left, top = (half - total_w * scale) / 2, (height - total_h * scale) / 2
        for name, x, y, w, h in screens:
            area(left + (x - x0) * scale + 2, top + (y - y0) * scale + 2, w * scale - 4, h * scale - 4,
                 pen["output"] in ("", name), name)
        draw.text(self, cr, "→", half, height / 2, gap, 22, (*fg, 0.4), lines=1)

        tw, th = pen["size_mm"] if all(pen["size_mm"]) else (1170, 728)
        scale = min((half - 16) / tw, (height - 16) / th)
        left, top = half + gap + (half - tw * scale) / 2, (height - th * scale) / 2
        draw.rounded_rect(cr, left - 8, top - 8, tw * scale + 16, th * scale + 16, 12)
        cr.set_source_rgba(*fg, 0.08)
        cr.fill()
        ax, ay, aw, ah = pen_maths.active_area({**pen, "size_mm": [tw, th]}) or (0, 0, tw, th)
        note = "Mouse mode" if pen["relative"] else "Active area"
        area(left + ax * scale, top + ay * scale, aw * scale, ah * scale, True,
             note + (" · turned 180°" if pen["left_handed"] else ""))
        draw.text(self, cr, "Screen", 0, height + 18, half, 11, (*fg, 0.6), lines=1)
        draw.text(self, cr, "Tablet", half + gap, height + 18, half, 11, (*fg, 0.6), lines=1)


class PressureGraph(Gtk.DrawingArea):
    """Pen pressure in, ink out. Drag the dots: left = where ink starts, right = where it is full."""
    MARGIN = 36, 14, 14, 30   # left, top, right, bottom

    def __init__(self, page):
        super().__init__(content_width=260, content_height=220)
        self.page = page
        self.dragging = None
        self.set_draw_func(self.draw)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.drag_begin)
        drag.connect("drag-update", self.drag_update)
        self.add_controller(drag)

    def box(self):
        left, top, right, bottom = self.MARGIN
        return left, top, self.get_width() - left - right, self.get_height() - top - bottom

    def dots(self):
        x, y, w, h = self.box()
        pen = self.page.pen
        return {"pressure_min": (x + pen["pressure_min"] * w, y + h), "pressure_max": (x + pen["pressure_max"] * w, y)}

    def drag_begin(self, _gesture, x, y):
        name, (dx, dy) = min(self.dots().items(), key=lambda item: math.hypot(x - item[1][0], y - item[1][1]))
        self.dragging = (name, x) if math.hypot(x - dx, y - dy) < 28 else None

    def drag_update(self, _gesture, offset_x, _offset_y):
        if not self.dragging:
            return
        name, start_x = self.dragging
        bx, _, bw, _ = self.box()
        pen = self.page.pen
        value = (start_x + offset_x - bx) / bw
        if name == "pressure_min":
            value = min(max(value, 0.0), 0.5, pen["pressure_max"] - 0.15)
        else:
            value = max(min(value, 1.0), 0.3, pen["pressure_min"] + 0.15)
        self.page.set_pen(name, round(value, 2))
        self.queue_draw()

    def draw(self, _area, cr, _width, _height):
        fg, accent, _ = draw.theme(self)
        x, y, w, h = self.box()
        cr.set_source_rgba(*fg, 0.12)
        cr.set_line_width(1)
        for i in range(5):
            cr.move_to(x + w * i / 4, y)
            cr.line_to(x + w * i / 4, y + h)
            cr.move_to(x, y + h * i / 4)
            cr.line_to(x + w, y + h * i / 4)
        cr.stroke()
        dots = self.dots()
        cr.move_to(x, y + h)
        cr.line_to(*dots["pressure_min"])
        cr.line_to(*dots["pressure_max"])
        cr.line_to(x + w, y)
        cr.set_source_rgba(*accent, 1)
        cr.set_line_width(3)
        cr.stroke()
        for dot in dots.values():
            cr.arc(*dot, 7, 0, 2 * math.pi)
            cr.fill()
        pen = self.page.pen
        draw.text(self, cr, f"starts {pen['pressure_min']:.0%}", x, y + h - 14, w / 2, 10, (*fg, 0.8), lines=1,
                  align=Pango.Alignment.LEFT)
        draw.text(self, cr, f"full at {pen['pressure_max']:.0%}", x + w / 2, y + 14, w / 2 - 4, 10, (*fg, 0.8),
                  lines=1, align=Pango.Alignment.RIGHT)
        draw.text(self, cr, "Pen pressure →", x, y + h + 16, w, 10, (*fg, 0.6), lines=1)


class TestPad(Gtk.DrawingArea):
    """Draw with the pen: the line gets thicker with pressure, the bar shows the value."""

    def __init__(self):
        super().__init__(content_width=290, content_height=220, hexpand=True)
        self.strokes = []
        self.touching = False
        self.pressure = 0.0
        self.set_draw_func(self.draw)
        stylus = Gtk.GestureStylus()
        stylus.connect("down", self.pen_down)
        stylus.connect("motion", self.pen_moved)
        stylus.connect("proximity", self.pen_moved)
        stylus.connect("up", self.pen_up)
        self.add_controller(stylus)

    def pen_down(self, stylus, x, y):
        self.touching = True
        self.strokes.append([])
        self.pen_moved(stylus, x, y)

    def pen_moved(self, stylus, x, y):
        found, pressure = stylus.get_axis(Gdk.AxisUse.PRESSURE)
        self.pressure = pressure if found and self.touching else 0.0
        if self.touching:
            self.strokes[-1].append((x, y, self.pressure))
        self.queue_draw()

    def pen_up(self, *_):
        self.touching = False
        self.pressure = 0.0
        self.queue_draw()

    def clear(self):
        self.strokes = []
        self.queue_draw()

    def draw(self, _area, cr, width, height):
        fg, accent, _ = draw.theme(self)
        if not self.strokes:
            draw.text(self, cr, "Draw here with the pen to test pressure", 0, height / 2, width - 30, 12, (*fg, 0.4))
        cr.set_line_cap(1)   # round
        cr.set_source_rgba(*fg, 0.9)
        for stroke in self.strokes:
            for (x1, y1, _), (x2, y2, pressure) in zip(stroke, stroke[1:]):
                cr.set_line_width(0.6 + 14 * pressure)
                cr.move_to(x1, y1)
                cr.line_to(x2, y2)
                cr.stroke()
        bar = height - 40
        draw.rounded_rect(cr, width - 22, 20, 8, bar, 4)
        cr.set_source_rgba(*fg, 0.1)
        cr.fill()
        if self.pressure:
            draw.rounded_rect(cr, width - 22, 20 + bar * (1 - self.pressure), 8, bar * self.pressure, 4)
            cr.set_source_rgba(*accent, 1)
            cr.fill()
        draw.text(self, cr, f"{self.pressure:.0%}", width - 46, 4, 50, 10, (*fg, 0.7), lines=1, middle=False)


class PenPage(Adw.PreferencesPage):
    def __init__(self, window):
        super().__init__()
        self.window = window
        pen = self.pen
        pen["screens"] = current_screens()   # the driver can't see the screens; the app notes them for it

        picture = Adw.PreferencesGroup(title="Work area",
                                       description="Which part of the tablet maps to which screen.")
        self.work_area = WorkArea(self)
        picture.add(Gtk.Frame(css_classes=["card"], child=self.work_area))
        self.add(picture)

        options = Adw.PreferencesGroup()
        handled = Adw.SwitchRow(title="Let the driver handle the pen",
                                subtitle="Turn off to use your desktop's own tablet settings instead",
                                active=pen["enabled"])
        handled.connect("notify::active", lambda row, _: self.set_pen("enabled", row.get_active()))
        options.add(handled)
        outputs = [s[0] for s in pen["screens"]]
        screen = Adw.ComboRow(title="Map to screen", model=Gtk.StringList.new(["All screens"] + outputs))
        screen.set_selected(outputs.index(pen["output"]) + 1 if pen["output"] in outputs else 0)
        screen.connect("notify::selected", lambda row, _: self.set_pen(
            "output", outputs[row.get_selected() - 1] if row.get_selected() else ""))
        options.add(screen)
        for key, title, subtitle in (
                ("proportional", "Keep proportions", "Trims the tablet area to the screen's shape so circles stay round"),
                ("left_handed", "Left-handed", "Turns the tablet around 180°"),
                ("relative", "Mouse mode", "The pen moves the cursor like a mouse instead of pointing at the screen")):
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=pen[key])
            row.connect("notify::active", lambda row, _, key=key: self.set_pen(key, row.get_active()))
            options.add(row)
        self.add(options)

        pressure = Adw.PreferencesGroup(
            title="Pressure", description="Drag the dots: left sets how hard you press before ink starts, right "
                                          "sets where it is full (lower = softer pen). Try it on the right.")
        row = Gtk.Box(spacing=12)
        self.graph = PressureGraph(self)
        row.append(Gtk.Frame(css_classes=["card"], child=self.graph))
        pad = TestPad()
        overlay = Gtk.Overlay(child=pad)
        clear = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Clear", halign=Gtk.Align.START,
                           valign=Gtk.Align.START, margin_top=8, margin_start=8, css_classes=["flat", "circular"])
        clear.connect("clicked", lambda *_: pad.clear())
        overlay.add_overlay(clear)
        row.append(Gtk.Frame(css_classes=["card"], child=overlay, hexpand=True))
        pressure.add(row)
        self.add(pressure)

    @property
    def pen(self):
        return self.window.settings["pen"]

    def set_pen(self, key, value):
        """Change a pen setting; the driver picks it up from the settings file within a second."""
        self.pen[key] = value
        self.window.changed()
        self.work_area.queue_draw()
