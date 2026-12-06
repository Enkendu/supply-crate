#!/usr/bin/env python3
"""Launcher for the Supply Crate web UI: same as `python3 -m supply_crate`, from any folder.

Kept so existing installs and the systemd service (ark-manager.service) keep working. The code is in supply_crate/.
    python3 ark-manager.py                       # http://localhost:8080 (this PC only)
    python3 ark-manager.py --lan --password XYZ  # other devices, login required
"""

import runpy
import sys
from pathlib import Path


def run() -> None:
    """Put this folder on the import path and run the supply_crate package as the program."""
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    runpy.run_module("supply_crate", run_name="__main__")  # sys.argv[0] stays ark-manager.py (--help text)


if __name__ == "__main__":
    run()
