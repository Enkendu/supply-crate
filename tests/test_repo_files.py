"""Programs in the repo are executable in git, so `scripts/check.sh` runs on GitHub and after a clone.

A clone on a drive without Unix permissions (core.fileMode false) never sees a missing executable bit, so this
checks what git itself records.
"""

import subprocess
import unittest

from supply_crate import REPO_DIR

from .support import CheckCase


def git_modes() -> dict[str, str]:
    """{path: mode} for every file git tracks, or {} when this isn't a git checkout."""
    try:
        out = subprocess.run(["git", "ls-files", "-s"], cwd=REPO_DIR, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    return {line.split("\t", 1)[1]: line.split()[0] for line in out.splitlines()}


class ExecutableTest(CheckCase):
    def test_programs_with_a_shebang_are_executable(self) -> None:
        modes = git_modes()
        if not modes:
            raise unittest.SkipTest("not a git checkout")
        for path, mode in sorted(modes.items()):
            if path.startswith(("tests/", "node_modules/")) or not (REPO_DIR / path).is_file():
                continue
            with (REPO_DIR / path).open("rb") as f:
                shebang = f.read(2) == b"#!"
            if shebang:
                self.check(f"{path} is executable (git update-index --chmod=+x {path})", mode == "100755", mode)
