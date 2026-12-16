"""Helpers shared by the tests: named checks, a saved environment, spare ports and small fake programs.

Every test module runs in the same Python process, so a module that changes `os.environ`, the working folder or
an attribute of a supply_crate module puts it back in `tearDownModule` (see `Sandbox`).
"""

import contextlib
import importlib
import io
import os
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from typing import Any

from supply_crate import export_pythonpath
from supply_crate.web.app import App, ManagerServer
from supply_crate.web.handlers import Handler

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


def run_main(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run `python3 -m supply_crate.MODULE ARGS...` in this process (so coverage and mutation testing see it):
    its main(), with stdout and stderr caught. The answer looks like subprocess.run's."""
    main = importlib.import_module(f"supply_crate.{module}").main
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([f"{module}.py", *args])
        except SystemExit as e:  # sys.exit(message) prints the message and exits 1, as Python does
            code = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
            if isinstance(e.code, str):
                print(e.code, file=sys.stderr)
    return subprocess.CompletedProcess([module, *args], code, out.getvalue(), err.getvalue())


class QuietHandler(Handler):
    """The manager's handler without the request log on stderr."""

    def log_message(self, fmt: str, *args: Any) -> None:
        """Log nothing."""


class InProcessManager:
    """The manager's web server running in this process, on a thread: the App and its request handlers, without the
    Discord bot and the scheduler (tests of those start the real manager as its own process).

    The handlers run in the test process, so coverage and mutation testing see them. Jobs still run the
    command-line tools as their own processes, as in the real manager. Call close() (tearDownModule).
    """

    def __init__(
        self, root: str | Path = "", password: str | None = None, port: int = 0, app: App | None = None, **app_args: Any
    ) -> None:
        """Serve `app`, or a new App on the server folders in ROOT (with PASSWORD and APP_ARGS), on PORT (0: any)."""
        export_pythonpath()  # as the manager does: jobs run `python3 -m supply_crate.…`
        self.app = app or App(Path(root).absolute(), password, **app_args)
        self.server = ManagerServer(("127.0.0.1", port), QuietHandler, self.app)
        self.port: int = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="test-manager")
        self.thread.start()

    def close(self) -> None:
        """Stop serving and close the port."""
        self.server.shutdown()
        self.server.server_close()
