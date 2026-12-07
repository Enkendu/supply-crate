"""scripts/find_duplicates.py: finds the same run of lines in two places, and the repo has none it doesn't allow."""

import contextlib
import importlib.util
import io
from types import ModuleType

from supply_crate import REPO_DIR

from .support import CheckCase


def finder() -> ModuleType:
    """scripts/find_duplicates.py as a module."""
    spec = importlib.util.spec_from_file_location("find_duplicates", REPO_DIR / "scripts" / "find_duplicates.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BODY = "\n".join(f"total = total + {n}" for n in range(8))


class FindDuplicatesTest(CheckCase):
    def test_finds_a_copy_in_another_file(self) -> None:
        """Re-indented and re-commented copies count; the run is reported as long as it goes."""
        f = finder()
        a = f.lines_that_count(f"def a():\n{BODY}\n", "a.py")
        b = f.lines_that_count(
            "# a copy\nif x:\n" + "\n".join("    " + line + "  " for line in BODY.split("\n")), "b.py"
        )
        clones = f.find_clones({"a.py": a, "b.py": b}, 6)
        self.check("one clone", len(clones) == 1, clones)
        self.check("all 8 lines", clones[0].lines == 8, clones[0])
        self.check("both places", [p[0] for p in clones[0].places] == ["a.py", "b.py"], clones[0].places)

    def test_short_runs_are_fine(self) -> None:
        f = finder()
        five = "\n".join(BODY.split("\n")[:5])
        files = {n: f.lines_that_count(five, n) for n in ("a.py", "b.py")}
        self.check("5 lines are not reported at 6", f.find_clones(files, 6) == [])

    def test_left_out_lines(self) -> None:
        """Blank lines, comments, docstrings, lone brackets and import lists are not code to compare."""
        f = finder()
        py = 'import os\nfrom x import (\n    a,\n    b,\n)\n"""Doc\nstring."""\n# note\n\n)\nx = 1\n'
        self.check("python", [ln.text for ln in f.lines_that_count(py, "m.py")] == ["x = 1"])
        js = "import {\n  html,\n  raw,\n} from './html.js';\n// note\n});\nconst y = 2;\n"
        self.check("javascript", [ln.text for ln in f.lines_that_count(js, "m.js")] == ["const y = 2;"])

    def test_the_repo_has_no_repeated_code(self) -> None:
        """The check scripts/check.sh runs: nothing repeated but what duplicates-allowed.txt keeps with a reason."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = finder().main([])
        self.check("no repeated code (run python3 scripts/find_duplicates.py)", code == 0, out.getvalue())
