#!/usr/bin/env python3
"""The XP-Pen driver (normally started by xppen-bt-session)."""
import sys

from xppen_bt.driver import main

sys.exit(main())
