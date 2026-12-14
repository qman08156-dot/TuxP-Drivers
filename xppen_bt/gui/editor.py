"""How actions are shown, and the small editor used everywhere to change one."""
from gi.repository import Gdk, Gtk

from .. import config, keys

KINDS = [("", "Remote's own key"), ("key", "Keyboard shortcut"), ("click", "Mouse button"), ("scroll", "Scroll"),
         ("group", "Switch key group"), ("wheel", "Switch wheel mode"), ("cmd", "Run command"), ("none", "Disabled")]
CHOICES = {"click": ["left", "right", "middle", "back", "forward"], "scroll": ["up", "down", "left", "right"],
           "group": ["next", "prev", "1", "2", "3", "4"], "wheel": ["next", "prev", "1", "2", "3", "4", "5", "6"]}
NAMES = {"leftctrl+z": "Undo", "leftctrl+leftshift+z": "Redo", "leftctrl+y": "Redo", "leftctrl+s": "Save",
         "leftctrl+c": "Copy", "leftctrl+v": "Paste", "leftctrl+x": "Cut", "leftctrl+a": "Select all",
         "leftctrl+o": "Open", "leftctrl+n": "New", "b": "Brush", "e": "Eraser", "space": "Pan",
         "leftctrl+kpplus": "Zoom in", "leftctrl+kpminus": "Zoom out", "tab": "Hide panels"}
MODIFIER_LABELS = {"leftctrl": "Ctrl", "rightctrl": "Ctrl", "leftshift": "Shift", "rightshift": "Shift",
                   "leftalt": "Alt", "rightalt": "AltGr", "leftmeta": "Super", "rightmeta": "Super"}
KEYVAL_LABELS = {"Return": "Enter", "Escape": "Esc", "BackSpace": "Backspace", "Prior": "PgUp", "Next": "PgDn",
                 "space": "Space"}


def key_label(code):
    """What a physical key types in the current keyboard layout: KEY_Z -> "Z", KEY_RIGHTBRACE -> "Ü" (Turkish)."""
    name = keys.name(code)
    if name in MODIFIER_LABELS:
        return MODIFIER_LABELS[name]
    found, entries, keyvals = Gdk.Display.get_default().map_keycode(code + 8)
    for entry, keyval in zip(entries if found else [], keyvals if found else []):
        if entry.group == 0 and entry.level == 0:
            char = Gdk.keyval_to_unicode(keyval)
            keyval_name = Gdk.keyval_name(keyval) or name
            if keyval_name.startswith("KP_"):
                return "Num " + (chr(char) if char > 32 else keyval_name[3:])
            if char > 32:
                return chr(char).upper()
            return KEYVAL_LABELS.get(keyval_name, keyval_name.replace("_", " "))
    return name.capitalize()


def combo_label(combo):
    if combo == config.WHEEL_BUTTON_SIGNAL:
        return "nothing"
    try:
        return "+".join(key_label(c) for c in keys.parse(combo))
    except ValueError:
        return combo


def describe(action, own_keys=""):
    """Short text for a key on the picture: "Undo", "Ctrl+Ü", "Next group" …"""
    kind, _, value = action.partition(":")
    if not action:
        return combo_label(own_keys) if own_keys else "Default"
    if kind == "key":
        try:
            return NAMES.get(keys.signature(keys.parse(value))) or combo_label(value)
        except ValueError:
            return value or "Shortcut?"
    if kind in ("group", "wheel"):
        what = "group" if kind == "group" else "wheel mode"
        return {"next": f"Next {what}", "prev": f"Previous {what}"}.get(value, f"{what.capitalize()} {value}")
    return {"click": f"{value.capitalize()} click", "scroll": f"Scroll {value}", "cmd": "Command",
            "none": "Off"}.get(kind, action)


class ActionEditor(Gtk.Box):
    """Pick what a button does. For shortcuts, the record button copies the keys you press."""

    def __init__(self, toast, action, on_change, vertical=False):
        super().__init__(spacing=6, valign=Gtk.Align.CENTER,
                         orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL)
        self.toast = toast
        self.on_change = on_change
        self.recording = None   # keys held while recording, or None
        self.loading = False    # True while showing an action, so it isn't reported as a change
        self.kind = Gtk.DropDown.new_from_strings([label for _, label in KINDS])
        self.kind.set_size_request(190, -1)
        self.entry = Gtk.Entry(width_chars=16, hexpand=vertical)
        self.choice = Gtk.DropDown()
        self.record = Gtk.Button(icon_name="media-record-symbolic", tooltip_text="Record keys from your keyboard")
        row = Gtk.Box(spacing=6)
        for widget in (self.entry, self.choice, self.record):
            row.append(widget)
        self.append(self.kind)
        self.append(row)

        self.show(action)
        self.kind.connect("notify::selected", self.kind_changed)
        self.choice.connect("notify::selected", lambda *_: self.changed())
        self.entry.connect("changed", lambda *_: self.changed())
        self.record.connect("clicked", lambda *_: self.start_recording())
        recorder = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        recorder.connect("key-pressed", self.key_down)
        recorder.connect("key-released", self.key_up)
        self.add_controller(recorder)

    def selected_kind(self):
        return KINDS[self.kind.get_selected()][0]

    def show(self, action):
        """Show an action without reporting it as a change."""
        self.loading = True
        kind, _, value = action.partition(":")
        kinds = [k for k, _ in KINDS]
        self.kind.set_selected(kinds.index(kind) if kind in kinds else 0)
        self.fit_to(kind)
        if kind in CHOICES and value in CHOICES[kind]:
            self.choice.set_selected(CHOICES[kind].index(value))
        elif kind in ("key", "cmd"):
            self.entry.set_text(value)
        self.loading = False

    def fit_to(self, kind):
        self.entry.set_visible(kind in ("key", "cmd"))
        self.entry.set_placeholder_text("ctrl+z" if kind == "key" else "command")
        self.record.set_visible(kind == "key")
        self.choice.set_visible(kind in CHOICES)
        if kind in CHOICES:
            self.choice.set_model(Gtk.StringList.new(CHOICES[kind]))

    def kind_changed(self, *_):
        if self.loading:
            return
        self.loading = True
        self.fit_to(self.selected_kind())
        self.entry.set_text("")
        self.loading = False
        self.changed()
        if self.selected_kind() == "key":
            self.start_recording()

    def action(self):
        kind = self.selected_kind()
        if kind in CHOICES:
            return f"{kind}:{CHOICES[kind][self.choice.get_selected()]}"
        if kind in ("key", "cmd"):
            return f"{kind}:{self.entry.get_text().strip()}"
        return kind

    def changed(self):
        if self.loading:
            return
        valid = True
        if self.selected_kind() == "key":
            try:
                keys.parse(self.entry.get_text())
            except ValueError:
                valid = False
        if valid:
            self.entry.remove_css_class("error")
        else:
            self.entry.add_css_class("error")
        self.on_change(self.action())

    # ----- recording keys
    def start_recording(self):
        self.recording = []
        self.record.add_css_class("destructive-action")
        self.record.grab_focus()
        self.toast("Press the keys on your keyboard (Esc cancels)")

    def stop_recording(self, codes):
        self.recording = None
        self.record.remove_css_class("destructive-action")
        if codes:
            self.entry.set_text(keys.short(codes))
            self.toast(f"Recorded {combo_label(keys.short(codes))}")

    def key_down(self, _controller, _keyval, keycode, _state):
        if self.recording is None:
            return False
        code = keycode - 8   # GTK key codes are the kernel's plus 8
        if keys.name(code) == "esc":
            self.stop_recording(None)
        elif code not in self.recording:
            self.recording.append(code)
            if not keys.is_modifier(code):
                self.stop_recording(self.recording)
        return True

    def key_up(self, _controller, _keyval, _keycode, _state):
        if self.recording:   # only modifiers were pressed, e.g. a plain Shift
            self.stop_recording(self.recording)
        return self.recording is not None
