"""Turns the Shortcut Remote's built-in keystrokes back into the buttons that sent them.

Over Bluetooth the remote has no real buttons: K1 types Ctrl+O, the wheel types Ctrl+Keypad+, and so on.
KeyDecoder groups the keys that go down together and names that combo; the driver looks the name up to
find the button. WheelButtonDetector finds the wheel button, which only sends empty keyboard reports.
Both are plain logic with no devices, so they can be tested on their own.
"""
from . import keys

COMBO_WINDOW = 0.03  # seconds: all keys of one combo arrive within this time


class Press:
    """One button press: the combo it sent and the keys it holds down."""

    def __init__(self, keys_down, held_modifiers):
        self.keys = set(keys_down)
        self.signal = keys.signature(self.keys)
        # If K5 (Ctrl) is held while K8 (Ctrl+Z) is pressed, K8 only adds "z"; this name includes the held Ctrl.
        self.signal_with_held = keys.signature(self.keys | held_modifiers) if held_modifiers else None
        self.release = None  # set by the driver: undoes the action when the button goes up


class KeyDecoder:
    def __init__(self, on_press, on_release):
        self.on_press = on_press
        self.on_release = on_release
        self.down = set()      # keys held right now
        self.pending = None    # keys of a combo still arriving
        self.deadline = 0.0
        self.active = []       # presses whose keys are still held

    def key(self, code, value, now):
        """Feed one key event: value 1 = down, 0 = up, 2 = repeat (ignored)."""
        if value == 1:
            self.down.add(code)
            if self.pending is None:
                self.pending, self.deadline = set(), now + COMBO_WINDOW
            self.pending.add(code)
        elif value == 0:
            self.down.discard(code)
            self.finish_combo()
            for press in [p for p in self.active if not p.keys & self.down]:
                self.active.remove(press)
                self.on_release(press)

    def tick(self, now):
        """Call after COMBO_WINDOW: a combo whose keys are all down by now is complete."""
        if self.pending is not None and now >= self.deadline:
            self.finish_combo()

    def finish_combo(self):
        if self.pending is None:
            return
        new_keys, self.pending = self.pending, None
        held = {c for c in self.down - new_keys if keys.is_modifier(c)}
        press = Press(new_keys, held)
        self.active.append(press)
        self.on_press(press)

    def release_all(self):
        """The remote went away: let go of everything."""
        self.pending = None
        self.down.clear()
        while self.active:
            self.on_release(self.active.pop())


class WheelButtonDetector:
    """The wheel button sends two empty keyboard reports (one when pressed, one when let go).

    An empty report right after a report with keys only means "keys released", so only an empty
    report that follows another empty one counts. Every second one of those starts a new press,
    and the button acts as a tap: a held key can never get stuck if a report goes missing.
    """
    KEYBOARD_REPORT = 0x06

    def __init__(self, on_tap):
        self.on_tap = on_tap
        self.previous_empty = True
        self.second_half = False

    def report(self, data):
        if not data or data[0] != self.KEYBOARD_REPORT:
            return
        empty = not any(data[1:])
        if empty and self.previous_empty:
            if not self.second_half:
                self.on_tap()
            self.second_half = not self.second_half
        self.previous_empty = empty
