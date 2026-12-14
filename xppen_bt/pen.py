"""Pen settings that work on every desktop.

The driver grabs the pen and passes its events on through a virtual tablet, changing them on the way:
which part of the tablet is used (keep proportions, left-handed), which screen it points at, and how
pressure feels. Desktops then see an ordinary tablet that needs no settings of its own.
(OpenTabletDriver works the same way.) PenMap is only the maths, so it can be tested without devices.
"""


def desktop_box(screens):
    """Bounding box (x, y, w, h) of all screens, or None. screens: [[name, x, y, w, h], ...]."""
    if not screens:
        return None
    left, top = min(s[1] for s in screens), min(s[2] for s in screens)
    return left, top, max(s[1] + s[3] for s in screens) - left, max(s[2] + s[4] for s in screens) - top


def target_screen(pen):
    """(x, y, w, h) of the screen the pen points at, or of the whole desktop."""
    for name, x, y, w, h in pen.get("screens") or []:
        if name == pen["output"]:
            return x, y, w, h
    return desktop_box(pen.get("screens"))


def active_area(pen, screen=None):
    """The part of the tablet (x, y, w, h in mm) that is used, or None for all of it.

    With "keep proportions" the tablet is trimmed to the screen's shape so circles stay round."""
    tw, th = pen["size_mm"]
    screen = screen or target_screen(pen)
    if not (pen["proportional"] and not pen["relative"] and screen and tw and th):
        return None
    ratio = screen[2] / screen[3] if len(screen) == 4 else screen[0] / screen[1]
    w, h = (tw, tw / ratio) if ratio > tw / th else (th * ratio, th)
    return (tw - w) / 2, (th - h) / 2, w, h


class PenMap:
    """Raw pen values in, values for the virtual tablet out."""

    def __init__(self, pen, x_range, y_range, pressure_max):
        self.ranges = (x_range, y_range)
        self.pressure_max = pressure_max
        self.flip = pen["left_handed"]
        self.low, self.high = pen["pressure_min"], pen["pressure_max"]
        tw, th = pen["size_mm"]
        area = active_area(pen)
        # Used part of the tablet and aimed-at part of the desktop, both as fractions (start, size) per axis.
        self.area = ((area[0] / tw, area[2] / tw), (area[1] / th, area[3] / th)) if area else ((0, 1), (0, 1))
        desktop, screen = desktop_box(pen.get("screens")), target_screen(pen)
        if desktop and screen:
            self.aim = (((screen[0] - desktop[0]) / desktop[2], screen[2] / desktop[2]),
                        ((screen[1] - desktop[1]) / desktop[3], screen[3] / desktop[3]))
        else:
            self.aim = ((0, 1), (0, 1))

    def position(self, axis, raw):
        """axis 0 = x, 1 = y."""
        low, high = self.ranges[axis]
        f = (raw - low) / (high - low)
        if self.flip:              # left-handed: the tablet is turned around
            f = 1 - f
        start, size = self.area[axis]
        f = min(max((f - start) / size, 0.0), 1.0)
        start, size = self.aim[axis]
        return round(low + (start + f * size) * (high - low))

    def pressure(self, raw):
        """Below "starts at" there is no ink; from "full at" on it is full pressure."""
        f = raw / self.pressure_max
        f = min(max((f - self.low) / (self.high - self.low), 0.0), 1.0)
        return round(f * self.pressure_max)
