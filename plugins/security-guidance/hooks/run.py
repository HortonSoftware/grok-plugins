#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Windows-safe launcher: no spaces in the hooks.json command, so Grok execs
this file directly (Unix shebang; Windows file association / PATHEXT)."""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
runpy.run_path(os.path.join(HERE, "hook.py"), run_name="__main__")
