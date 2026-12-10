"""Supply Crate's tests. Run them all from the repo folder with `python3 -m unittest` (or `python3 -m pytest`).

The tests never touch your real settings folder: before any test module is loaded, ARK_MANAGER_CONFIG points at a
throwaway folder (removed when the run ends), so managers and bots started by the tests save their settings there.

They never run your real `docker` either: a stand-in that refuses every command comes first on PATH. A test that
needs Docker puts its own fake `docker` in front of it.
"""

import atexit
import os
import shutil
import tempfile

from .support import write_program

_config = tempfile.mkdtemp(prefix="supply-crate-tests-")
os.environ["ARK_MANAGER_CONFIG"] = _config
atexit.register(shutil.rmtree, _config, True)

_no_docker = tempfile.mkdtemp(prefix="supply-crate-tests-bin-")
write_program(_no_docker, "docker", '#!/bin/sh\necho "docker $*: the tests never run the real docker" >&2\nexit 1\n')
os.environ["PATH"] = _no_docker + os.pathsep + os.environ.get("PATH", "")
atexit.register(shutil.rmtree, _no_docker, True)
