"""Supply Crate: ARK: Survival Evolved server manager for Linux.

Run the web UI with  python3 -m supply_crate  from the repo folder (or with the ark-manager.py launcher, which works
from anywhere). Modules that are also command-line tools run as  python3 -m supply_crate.<module> ...  (for example
supply_crate.rcon, supply_crate.backups, supply_crate.launchline).

The package lives inside the repo checkout and uses files next to it: the built page (ark-settings-editor.html),
templates/ and scripts/. It needs nothing but Python's standard library, Bash and Docker.
"""

import logging
import os
import sys
from pathlib import Path
from typing import TypeAlias

StrPath: TypeAlias = str | os.PathLike[str]  # a path given as text or as a Path

PACKAGE_DIR = Path(__file__).absolute().parent
REPO_DIR = PACKAGE_DIR.parent  # the repo checkout: ark-settings-editor.html, templates/, scripts/


def module(name: str) -> str:
    """Full name of one of the package's modules, e.g. "supply_crate.backups", for `python3 -m`."""
    return f"{__name__}.{name}"


def module_command(name: str, *args: StrPath) -> list[str]:
    """Command line that runs one of the package's modules as a program with this Python.

    The child process finds the package through PYTHONPATH (see export_pythonpath), whatever its working folder.
    """
    return [sys.executable, "-m", module(name), *(os.fspath(a) for a in args)]


def setup_logging() -> None:
    """Send log messages (INFO and up) to stderr, which is the journal when the manager runs as a service.

    Each line names its level and the module that wrote it: "INFO supply_crate.schedules: ...".
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def export_pythonpath() -> None:
    """Put the repo folder first on PYTHONPATH, so child processes can run `python3 -m supply_crate.…`."""
    old = os.environ.get("PYTHONPATH")
    parts = [p for p in (old or "").split(os.pathsep) if p and p != str(REPO_DIR)]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REPO_DIR), *parts])
