"""Helpers shared by the tests: named checks, a saved environment, spare ports and small fake programs.

Every test module runs in the same Python process, so a module that changes `os.environ`, the working folder or
an attribute of a supply_crate module puts it back in `tearDownModule` (see `Sandbox`).
"""

import os
import socket
import unittest
from pathlib import Path

REPO = str(Path(__file__).resolve().parent.parent)


class CheckCase(unittest.TestCase):
    """A TestCase with `check(name, ok, extra)`: one named sub-test per check, and a failed check doesn't stop the
    test, so one run reports every check that fails (as the old PASS/FAIL scripts did)."""

    def check(self, name: str, ok: object, extra: object = "") -> None:
        """Record the check `name`; it fails when `ok` is falsy, and the message then shows `extra`."""
        with self.subTest(name):
            if not ok:
                self.fail(f"{name}  [{extra}]" if extra else name)


class Sandbox:
    """Remembers the environment, the working folder and any module attributes a test module replaces,
    and puts them all back with `restore()`."""

    def __init__(self) -> None:
        self.environ = dict(os.environ)
        self.cwd = os.getcwd()
        self.patched: list[tuple[object, str, object]] = []

    def setattr(self, target: object, name: str, value: object) -> None:
        """Replace `target.name` with `value` until `restore()`."""
        self.patched.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def restore(self) -> None:
        """Undo every change: module attributes, working folder and environment."""
        for target, name, old in reversed(self.patched):
            setattr(target, name, old)
        self.patched.clear()
        os.chdir(self.cwd)
        os.environ.clear()
        os.environ.update(self.environ)


def free_port() -> int:
    """A TCP port that nothing on this PC is listening on right now."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def write_program(folder: str, name: str, text: str) -> str:
    """Write an executable script (a fake `docker`, `python3`, ...) into `folder` and return its path."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    Path(path).write_text(text)
    os.chmod(path, 0o755)
    return path
