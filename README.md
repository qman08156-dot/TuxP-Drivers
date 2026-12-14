<p align="center"><img src="data/tuxp.png" width="160" alt="TuxP logo"></p>

# TuxP Driver — XP-Pen tablets over Bluetooth (unofficial)

Copyright (C) 2026 qman08156-dot · Logo based on Tux by Larry Ewing, made with The GIMP.

A driver for the **XP-Pen Deco Pro (Gen 2)** tablet and its **Shortcut Remote (ACK05)** over Bluetooth,
working like XP-Pen's Windows app: key groups, wheel modes, a profile per app, a popup when switching,
pen area / screen / pressure, battery levels and a tray icon. XP-Pen's own Linux driver only works over
a USB cable. Not affiliated with XP-Pen.

## How it works

Over Bluetooth the remote has no real buttons: each key types a fixed shortcut (K1 = Ctrl+O, the wheel =
Ctrl+Keypad±) and the wheel button sends an empty keyboard report. The driver grabs the remote, works out
which button sent what, and does what you set for that button instead. It also passes the pen through a
virtual tablet with your pen settings applied, so they work the same on every desktop.

| Program | What it does | Code |
|---|---|---|
| `xppen-bt-session` | Starts with your desktop. Runs the driver (restarting it if needed), follows the focused app, tray icon, battery warnings, popup | `xppen_bt/desktop/` |
| driver (started by the session) | Grabs the remote and the pen, runs the actions, applies pen settings | `xppen_bt/driver.py`, `decoder.py`, `pen.py`, `keys.py` |
| `xppen-bt` | The settings window; only runs while open | `xppen_bt/gui/` |

Settings live in `~/.config/xppen-bt/config.json` (the window writes it, the driver reloads it by itself).
Older settings files are upgraded when loaded (`config.upgrade`), keeping a copy of the old file.

## Desktops

Everything except per-app profiles works on any Wayland or X11 desktop. Per-app profiles need to know the
focused app:

| Desktop | Per-app profiles |
|---|---|
| Hyprland, Sway, i3, niri | yes |
| KDE Plasma (Wayland) | yes (a small KWin script is loaded) |
| GNOME (Wayland) | with the [Window Calls](https://github.com/ickyicky/window-calls) extension |
| Any X11 desktop (XFCE, Cinnamon, MATE, …) | yes (needs `xprop`) |

The popup is a desktop notification by default; with [Quickshell](https://quickshell.org) installed you can
pick an on-screen popup instead. The tray icon needs a tray that supports StatusNotifierItem (KDE,
most bars; GNOME needs the AppIndicator extension). The settings window opens from the app menu either way.

## Install

Dependencies (GTK ≥ 4.10 and libadwaita ≥ 1.5, i.e. Ubuntu 24.04 / Debian 13 / Fedora 40 or newer):

| Distro | Command |
|---|---|
| Arch | `sudo pacman -S python python-gobject python-evdev gtk4 libadwaita libdbusmenu-glib` |
| Debian / Ubuntu | `sudo apt install python3 python3-gi python3-evdev gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-dbusmenu-glib-0.4` |
| Fedora | `sudo dnf install python3 python3-gobject python3-evdev gtk4 libadwaita libdbusmenu` |
| openSUSE | `sudo zypper install python3 python3-gobject python3-evdev typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Dbusmenu-0_4` |

Then, from this folder:

```
sudo make install          # Arch: cd packaging/arch && makepkg -si
```

This installs a udev rule that lets the logged-in user use XP-Pen devices; unplug/replug or reconnect the
devices once afterwards. The driver starts with GNOME, KDE, XFCE, Cinnamon and other desktops that run
autostart entries. On Hyprland, Sway, niri and similar, turn it on once:

```
systemctl --user enable --now xppen-bt      # or start "xppen-bt-session" from your compositor's config
```

Remove it with `sudo make uninstall`.

## Checking it

```
make test                                    # logic tests, no devices needed
journalctl --user -u xppen-bt -f             # what the driver sees, including keys no button is set to
```

## License

GPL-3.0-or-later. You may use, change and share it; anything you distribute based on it must stay under the GPL with its source available. See `LICENSE`.
