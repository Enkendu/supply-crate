"""scripts/mutation_scores.py: module scores from mutmut's results, the floors file and the pass/fail decision."""

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path
from types import ModuleType

from .support import REPO, CheckCase


def load_script() -> ModuleType:
    """scripts/mutation_scores.py as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("mutation_scores", Path(REPO, "scripts", "mutation_scores.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ms = load_script()


def write_meta(mutants: Path, module: str, codes: list[int | None]) -> None:
    """A mutmut .meta file for MODULE whose mutants ended with CODES."""
    meta = mutants / f"{module}.meta"
    meta.parent.mkdir(parents=True, exist_ok=True)
    keys = {f"{module}.x_f__mutmut_{n}": code for n, code in enumerate(codes, 1)}
    meta.write_text(json.dumps({"exit_code_by_key": keys}))


class MutationScoresTest(CheckCase):
    """Two modules: a.py (3 of 4 caught, 1 skipped) and b.py (1 of 4 caught, 2 without tests)."""

    def setUp(self) -> None:
        """The mutants folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mutants = Path(tmp.name)
        write_meta(self.mutants, "pkg/a.py", [1, 3, 36, 0, 34])  # killed, killed, timeout, survived; skipped
        write_meta(self.mutants, "pkg/sub/b.py", [1, 33, 5, -11, None])  # killed, 2 no tests, segfault; unchecked

    def run_check(self, modules: list[str], min_score: float, floors: dict[str, float]) -> tuple[list[str], str]:
        """check()'s failures (on the last run's scores of MODULES) and what it printed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            scores = ms.run_scores(modules, self.mutants)
            failures = ms.check(scores, min_score, {m: ms.Floor(f) for m, f in floors.items()})
        return failures, out.getvalue()

    def test_module_score(self) -> None:
        """Caught = killed or timed out; skipped and unchecked mutants don't count."""
        a = ms.module_score("pkg/a.py", self.mutants)
        b = ms.module_score("pkg/sub/b.py", self.mutants)
        self.check("a: 3 of 4", (a.caught, a.total, a.no_tests, a.percent) == (3, 4, 0, 75.0), a)
        self.check("b: 1 of 4, 2 without tests", (b.caught, b.total, b.no_tests) == (1, 4, 2), b)
        self.check("not mutated: None", ms.module_score("pkg/c.py", self.mutants) is None)
        self.check("no mutants: 100%", ms.Score().percent == 100.0)

    def test_check(self) -> None:
        """A module under its floor fails, and so does a joint score under the minimum; new modules have no floor."""
        failures, out = self.run_check(["pkg/a.py", "pkg/sub/b.py", "pkg/c.py"], 0, {"pkg/a.py": 70})
        self.check("over the floors: passes", failures == [], failures)
        self.check(
            "prints each module and the joint score",
            "75.0%  (3 of 4; floor 70%)" in out
            and "no floor yet" in out
            and "Mutation score: 50.0% (4 of 8 mutants caught; 2 reached" in out,
            out,
        )
        failures, _ = self.run_check(["pkg/a.py", "pkg/sub/b.py"], 0, {"pkg/sub/b.py": 26})
        self.check("under a floor", failures == ["pkg/sub/b.py is at 25.0%, under its floor of 26%"], failures)
        failures, _ = self.run_check(["pkg/a.py", "pkg/sub/b.py"], 51, {})
        self.check("under the minimum", failures == ["the score is under the minimum of 51%"], failures)
        failures, out = self.run_check(["pkg/c.py"], 51, {})
        self.check("nothing tested: passes", failures == [] and "No mutants were tested." in out, (failures, out))

    def test_save_and_combine(self) -> None:
        """Groups save their counts; the joined counts give the same check as one run of every module."""
        first, second = self.mutants / "scores-1.json", self.mutants / "scores-2.json"
        ms.save_scores(ms.run_scores(["pkg/a.py"], self.mutants), first)
        ms.save_scores(ms.run_scores(["pkg/sub/b.py", "pkg/c.py"], self.mutants), second)
        joined = ms.load_scores([first, second])
        self.check(
            "joined",
            {m: (s.caught, s.total, s.no_tests) for m, s in joined.items()}
            == {"pkg/a.py": (3, 4, 0), "pkg/sub/b.py": (1, 4, 2)},
            joined,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.check("under the minimum", ms.check(joined, 51, {}) == ["the score is under the minimum of 51%"])

    def test_groups(self) -> None:
        """Heaviest first, each into the lightest group; new modules are weighed by their lines."""
        weights = {"a": 9, "b": 5, "c": 4, "d": 3, "e": 1}
        self.check("balanced", ms.groups(list(weights), weights, 2) == [["a", "d"], ["b", "c", "e"]])
        self.check("more groups than modules", ms.groups(["a"], {"a": 1}, 3) == [["a"], [], []])
        self.check("weight from the floors file", ms.weight("m.py", {"m.py": ms.Floor(50, 120)}) == 120)
        self.check(
            "weight of a new module: its lines / 4",
            ms.weight("scripts/mutation_scores.py", {})
            == len(Path(REPO, "scripts/mutation_scores.py").read_text().splitlines()) // 4,
        )
        every = ms.all_modules()
        with contextlib.redirect_stdout(io.StringIO()):
            split = [ms.main(["x", "--group", f"{k}/4"]) for k in (1, 2, 3, 4)]
        self.check("every module listed", "supply_crate/scheduler/core.py" in every and split == [0, 0, 0, 0])
        floors = ms.read_floors()
        parts = ms.groups(every, {m: ms.weight(m, floors) for m in every}, 4)
        loads = [sum(ms.weight(m, floors) for m in part) for part in parts]
        self.check(
            "the repo's 4 groups: every module once, loads within 5%",
            sorted(m for part in parts for m in part) == every and max(loads) < 1.05 * min(loads),
            loads,
        )

    def test_floors(self) -> None:
        """--floors writes MARGIN points under each score and the count, and read_floors reads it back."""
        text = ms.floors_text(ms.last_run_scores(self.mutants))
        self.check("two floors", text.splitlines()[-2:] == ["pkg/a.py 73 4", "pkg/sub/b.py 23 4"], text)
        path = self.mutants / "floors.txt"
        path.write_text(text + "\n  # a comment\npkg/d.py 5  # why\n")
        self.check(
            "read back",
            ms.read_floors(path)
            == {"pkg/a.py": ms.Floor(73.0, 4), "pkg/sub/b.py": ms.Floor(23.0, 4), "pkg/d.py": ms.Floor(5.0, 0)},
            ms.read_floors(path),
        )
        self.check("the repo's floors file reads", ms.read_floors()["supply_crate/backups.py"].mutants > 0)
        saved = self.mutants / "scores.json"
        ms.save_scores(ms.last_run_scores(self.mutants), saved)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ms.main(["mutation_scores.py", "--floors", str(saved)])
        self.check("--floors from saved counts", code == 0 and out.getvalue() == text, out.getvalue())

    def test_command_line(self) -> None:
        """Usage on bad arguments."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            codes = [
                ms.main(["mutation_scores.py"]),
                ms.main(["mutation_scores.py", "--bad"]),
                ms.main(["mutation_scores.py", "--group", "5/4"]),
                ms.main(["mutation_scores.py", "--group", "x"]),
            ]
        self.check("usage, exit 2", codes == [2, 2, 2, 2] and "Usage" in out.getvalue(), (codes, out.getvalue()))
