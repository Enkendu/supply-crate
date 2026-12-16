#!/usr/bin/env python3
"""Read mutmut's results and check the mutation scores against their floors (scripts/mutation-python.sh runs this).

Usage (from the repo folder, after `mutmut run`):
    python3 scripts/mutation_scores.py [--min-score N] MODULE.py...
        print the score of the modules given and fail when one is below its floor in
        scripts/mutation-floors.txt, or when their joint score is below N percent
    python3 scripts/mutation_scores.py --floors
        print a new floors file from the last run of every module (2 points under each module's score)

A module's score is the share of its mutants the tests catch (killed or timed out). Missed: survived, reached by
no test in the test process ("no tests"), suspicious or crashed. Mutants mutmut skipped or didn't check don't count.
"""

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).absolute().parent.parent
MUTANTS = REPO / "mutants"
FLOORS = REPO / "scripts" / "mutation-floors.txt"
MARGIN = 2  # points a floor stays under the measured score: a few mutants time out on one run and not the next

# mutmut's exit codes (mutmut/stats.py, status_by_exit_code)
CAUGHT = {1, 3, 24, -24, 36, 152, 255}
NO_TESTS = {5, 33}
NOT_COUNTED = {None, 2, 34, 37}


@dataclass
class Score:
    """The mutants of one module (or several) and how many the tests caught."""

    caught: int = 0
    total: int = 0
    no_tests: int = 0

    @property
    def percent(self) -> float:
        """The share caught, in percent (100 with no mutants)."""
        return 100 * self.caught / self.total if self.total else 100.0

    def add(self, other: "Score") -> None:
        """Count OTHER's mutants too."""
        self.caught += other.caught
        self.total += other.total
        self.no_tests += other.no_tests


def module_score(module: str, mutants: Path = MUTANTS) -> Score | None:
    """The score of MODULE (a path like supply_crate/rcon.py) in the last run, or None when it wasn't mutated."""
    meta = mutants / f"{module}.meta"
    if not meta.is_file():
        return None
    score = Score()
    for code in json.loads(meta.read_text(encoding="utf-8"))["exit_code_by_key"].values():
        if code in NOT_COUNTED:
            continue
        score.total += 1
        score.caught += code in CAUGHT
        score.no_tests += code in NO_TESTS
    return score


def read_floors(path: Path = FLOORS) -> dict[str, float]:
    """The floors file: one `module percent` per line; # starts a comment."""
    floors: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        words = line.split("#", 1)[0].split()
        if words:
            floors[words[0]] = float(words[1])
    return floors


def check(modules: list[str], min_score: float, floors: dict[str, float], mutants: Path = MUTANTS) -> list[str]:
    """Print each module's score and the joint one; returns the reasons the run fails (none: it passes)."""
    joint = Score()
    failures: list[str] = []
    for module in modules:
        score = module_score(module, mutants)
        if score is None:
            continue
        joint.add(score)
        floor = floors.get(module)
        note = f"floor {floor:g}%" if floor is not None else "no floor yet"
        print(f"  {module:42} {score.percent:5.1f}%  ({score.caught} of {score.total}; {note})")
        if floor is not None and score.percent < floor:
            failures.append(f"{module} is at {score.percent:.1f}%, under its floor of {floor:g}%")
    if not joint.total:
        print("No mutants were tested.")
        return failures
    print(f"Mutation score: {joint.percent:.1f}% ({joint.caught} of {joint.total} mutants caught", end="")
    print(f"; {joint.no_tests} reached by no test in the test process)")
    if min_score and joint.percent < min_score:
        failures.append(f"the score is under the minimum of {min_score:g}%")
    return failures


def floors_text(mutants: Path = MUTANTS) -> str:
    """A floors file for every module of the last run: MARGIN points under each score, rounded down."""
    lines = [
        "# The lowest mutation score each module may have, in percent (scripts/mutation_scores.py checks it on",
        "# every run, GitHub's included). Written by `python3 scripts/mutation_scores.py --floors` after a run of",
        f"# every module, {MARGIN} points under each module's score. Raise a floor with the tests; never lower it to",
        "# let a change in (unless the change removes tested code, and then say so).",
    ]
    for meta in sorted(mutants.rglob("*.py.meta")):
        module = str(meta.relative_to(mutants))[: -len(".meta")]
        score = module_score(module, mutants)
        if score and score.total:
            lines.append(f"{module} {max(0, math.floor(score.percent) - MARGIN)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    """The command line (see the module docstring)."""
    args = argv[1:]
    if args == ["--floors"]:
        print(floors_text(), end="")
        return 0
    min_score = 0.0
    if args[:1] == ["--min-score"] and len(args) > 1:
        min_score = float(args[1])
        args = args[2:]
    if not args or any(a.startswith("-") for a in args):
        print(__doc__)
        return 2
    failures = check(args, min_score, read_floors())
    for reason in failures:
        print(f"FAIL: {reason}")
    print("List the survivors with `mutmut results`, show one with `mutmut show <name>`.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
