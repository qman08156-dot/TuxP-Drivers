"""Small cairo helpers shared by the pictures in the app."""
import math

from gi.repository import Adw, Pango, PangoCairo


def theme(widget):
    """(text colour, accent colour, dark mode) as cairo RGBA tuples."""
    style = Adw.StyleManager.get_default()
    fg = widget.get_color()
    if hasattr(style, "get_accent_color_rgba"):   # libadwaita 1.6+ follows the system accent colour
        accent = style.get_accent_color_rgba()
        accent = (accent.red, accent.green, accent.blue)
    else:
        accent = (0.21, 0.52, 0.89)               # libadwaita's default blue
    return (fg.red, fg.green, fg.blue), accent, style.get_dark()


def rounded_rect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def text(widget, cr, label, x, y, width, size, rgba, bold=False, lines=2, align=Pango.Alignment.CENTER,
         middle=True):
    """Draw wrapped text in a box `width` wide; y is the middle line (or the top if middle=False)."""
    layout = PangoCairo.create_layout(cr)
    font = widget.get_pango_context().get_font_description().copy()
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
    layout.set_font_description(font)
    layout.set_width(int(max(width, 1) * Pango.SCALE))
    layout.set_alignment(align)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_ellipsize(Pango.EllipsizeMode.END)
    layout.set_height(-lines)
    layout.set_text(label, -1)
    height = layout.get_pixel_extents()[1].height
    cr.set_source_rgba(*rgba)
    cr.move_to(x, y - height / 2 if middle else y)
    PangoCairo.show_layout(cr, layout)
