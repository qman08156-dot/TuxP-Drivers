#!/usr/bin/env python3
"""Background part for the desktop session: starts the driver, tray icon, battery warnings, popup."""
import sys

from xppen_bt.desktop.session import main

sys.exit(main())
