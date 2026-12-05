"""Supply Crate's tests. Run them all from the repo folder with `python3 -m unittest` (or `python3 -m pytest`).

The tests never touch your real settings folder: before any test module is loaded, ARK_MANAGER_CONFIG points at a
throwaway folder (removed when the run ends), so managers and bots started by the tests save their settings there.
"""

import atexit
import os
import shutil
import tempfile

_config = tempfile.mkdtemp(prefix="supply-crate-tests-")
os.environ["ARK_MANAGER_CONFIG"] = _config
atexit.register(shutil.rmtree, _config, True)
