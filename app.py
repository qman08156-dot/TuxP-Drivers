#!/usr/bin/env python3
"""Open the TuxP Driver app.  --background: tray only (used at login)  --apply-pen: write pen settings and exit"""
import sys

from xppen_bt.gui.app import main

sys.exit(main())
