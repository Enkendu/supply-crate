"""python3 -m supply_crate: the web UI (see manager.py for the options)."""

import contextlib

from .manager import main

with contextlib.suppress(KeyboardInterrupt):
    main()
