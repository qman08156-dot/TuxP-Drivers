"""Key combos written as physical keys with the kernel's names: "ctrl+z", "leftctrl+leftshift+z", "kpplus"."""
from evdev import ecodes

ALIASES = {"ctrl": "leftctrl", "shift": "leftshift", "alt": "leftalt", "altgr": "rightalt", "super": "leftmeta"}
MODIFIERS = ["leftctrl", "rightctrl", "leftshift", "rightshift", "leftalt", "rightalt", "leftmeta", "rightmeta"]


def name(code):
    """Kernel key code -> short name: 29 -> "leftctrl", 272 -> "btn_left"."""
    full = ecodes.KEY.get(code) or ecodes.BTN.get(code) or str(code)
    if not isinstance(full, str):   # some codes have several names, e.g. BTN_LEFT / BTN_MOUSE
        real = [n for n in full if "_MIN_" not in n and "_MAX" not in n]   # skip range markers like KEY_MIN_INTERESTING
        full = (real or full)[0]
    return full.lower().removeprefix("key_")


def code(key):
    """Short name -> kernel key code. Raises ValueError for unknown names."""
    key = ALIASES.get(key, key).upper()
    found = ecodes.ecodes.get("KEY_" + key, ecodes.ecodes.get(key))
    if found is None:
        raise ValueError(f"unknown key: {key.lower()}")
    return found


def parse(combo):
    """ "ctrl+shift+z" -> [29, 42, 44] (in the order to press them)."""
    codes = [code(part) for part in combo.lower().replace(" ", "").split("+") if part]
    if not codes:
        raise ValueError("empty shortcut")
    return codes


def order(codes):
    """Modifiers first, in a fixed order, then the other keys."""
    def rank(c):
        n = name(c)
        return (0, MODIFIERS.index(n), "") if n in MODIFIERS else (1, 0, n)
    return sorted(codes, key=rank)


def signature(codes):
    """A stable name for keys pressed together: {44, 29} -> "leftctrl+z"."""
    return "+".join(name(c) for c in order(codes))


def short(codes):
    """Keys -> the readable form used in the settings file: [29, 44] -> "ctrl+z"."""
    shorter = {full: alias for alias, full in ALIASES.items()}
    return "+".join(shorter.get(name(c), name(c)) for c in order(codes))


def is_modifier(c):
    return name(c) in MODIFIERS
