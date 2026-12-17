#!/usr/bin/env python3
"""Read mutmut's results and check the mutation scores against their floors (scripts/mutation-python.sh runs this).

Usage (from the repo folder):
    python3 scripts/mutation_scores.py [--min-score N] [--save FILE] MODULE.py...
        after `mutmut run`: print the score of the modules given and fail when one is below its floor in
        scripts/mutation-floors.txt, or when their joint score is below N percent; --save also writes the
        modules' counts to FILE (JSON) for --combine
    python3 scripts/mutation_scores.py --combine [--min-score N] FILE...
        the same check on the counts saved by several runs (GitHub's groups of a run of every module)
    python3 scripts/mutation_scores.py --group K/N
        print the modules of group K of N: every module, split into N groups of about the same number of mutants
        (the counts in the floors file), so N machines can share a run of every module
    python3 scripts/mutation_scores.py --floors [FILE...]
        print a new floors file, 2 points under each module's score: from the counts saved in FILEs (GitHub's
        groups of its weekly run: its artifacts mutation-scores-1 to 4), or else from a local run of every module.
        GitHub's scores are a little lower than a local run's on some modules, and it is GitHub that enforces
        the floors, so take them from GitHub's run.

A module's score is the share of its mutants the tests catch (killed or timed out). Missed: survived, reached by
no test in the test process ("no tests"), suspicious or crashed. Mutants mutmut skipped or didn't check don't count.
"""

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).absolute().parent.parent
PACKAGE = REPO / "supply_crate"
MUTANTS = REPO / "mutants"
FLOORS = REPO / "scripts" / "mutation-floors.txt"
MARGIN = 2  # points a floor stays under the measured score: a few mutants time out on one run and not the next
LINES_PER_MUTANT = 4  # a module missing from the floors file (a new one) is weighed by its lines, about 1 in 4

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


@dataclass
class Floor:
    """A module's line in the floors file: its lowest allowed score and its number of mutants in the last run."""

    percent: float
    mutants: int = 0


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


def run_scores(modules: list[str], mutants: Path = MUTANTS) -> dict[str, Score]:
    """The scores of the MODULES that were mutated in the last run."""
    scores = {module: module_score(module, mutants) for module in modules}
    return {module: score for module, score in scores.items() if score is not None}


def save_scores(scores: dict[str, Score], path: Path) -> None:
    """Write the counts to PATH (JSON: module -> [caught, total, no tests])."""
    counts = {module: [s.caught, s.total, s.no_tests] for module, s in scores.items()}
    path.write_text(json.dumps(counts, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def load_scores(paths: list[Path]) -> dict[str, Score]:
    """The counts saved in PATHS, joined (a module in several files: the last one wins)."""
    scores: dict[str, Score] = {}
    for path in paths:
        for module, (caught, total, no_tests) in json.loads(path.read_text(encoding="utf-8")).items():
            scores[module] = Score(caught, total, no_tests)
    return scores


def read_floors(path: Path = FLOORS) -> dict[str, Floor]:
    """The floors file: one `module percent [mutants]` per line; # starts a comment."""
    floors: dict[str, Floor] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        words = line.split("#", 1)[0].split()
        if words:
            floors[words[0]] = Floor(float(words[1]), int(words[2]) if len(words) > 2 else 0)
    return floors


def check(scores: dict[str, Score], min_score: float, floors: dict[str, Floor]) -> list[str]:
    """Print each module's score and the joint one; returns the reasons the run fails (none: it passes)."""
    joint = Score()
    failures: list[str] = []
    for module, score in scores.items():
        joint.add(score)
        floor = floors.get(module)
        note = f"floor {floor.percent:g}%" if floor is not None else "no floor yet"
        print(f"  {module:42} {score.percent:5.1f}%  ({score.caught} of {score.total}; {note})")
        if floor is not None and score.percent < floor.percent:
            failures.append(f"{module} is at {score.percent:.1f}%, under its floor of {floor.percent:g}%")
    if not joint.total:
        print("No mutants were tested.")
        return failures
    print(f"Mutation score: {joint.percent:.1f}% ({joint.caught} of {joint.total} mutants caught", end="")
    print(f"; {joint.no_tests} reached by no test in the test process)")
    if min_score and joint.percent < min_score:
        failures.append(f"the score is under the minimum of {min_score:g}%")
    return failures


def all_modules(package: Path = PACKAGE) -> list[str]:
    """Every module of the package, as paths from the repo folder (supply_crate/...py)."""
    return sorted(str(p.relative_to(package.parent)) for p in package.rglob("*.py"))


def weight(module: str, floors: dict[str, Floor], repo: Path = REPO) -> int:
    """About how many mutants MODULE has: the floors file's count, or its lines / LINES_PER_MUTANT when unknown."""
    floor = floors.get(module)
    if floor is not None and floor.mutants:
        return floor.mutants
    return len((repo / module).read_text(encoding="utf-8").splitlines()) // LINES_PER_MUTANT


def groups(modules: list[str], weights: dict[str, int], count: int) -> list[list[str]]:
    """MODULES split into COUNT groups of about the same weight: the heaviest first, each into the lightest group."""
    split: list[list[str]] = [[] for _ in range(count)]
    loads = [0] * count
    for module in sorted(modules, key=lambda m: (-weights[m], m)):
        lightest = loads.index(min(loads))
        split[lightest].append(module)
        loads[lightest] += weights[module]
    return [sorted(group) for group in split]


def last_run_scores(mutants: Path = MUTANTS) -> dict[str, Score]:
    """The scores of every module mutated in the last local run."""
    modules = sorted(str(meta.relative_to(mutants))[: -len(".meta")] for meta in mutants.rglob("*.py.meta"))
    return run_scores(modules, mutants)


def floors_text(scores: dict[str, Score]) -> str:
    """A floors file for SCORES: MARGIN points under each score, rounded down, and the number of mutants."""
    lines = [
        "# The lowest mutation score each module may have, in percent, and its number of mutants in the last run",
        "# (scripts/mutation_scores.py checks the floors on every run, GitHub's included, and splits a run of every",
        "# module into groups by the counts). Written by `python3 scripts/mutation_scores.py --floors scores-*.json`",
        f"# from GitHub's weekly run, {MARGIN} points under each module's score. Raise a floor with the tests; never",
        "# lower it to let a change in (unless the change removes tested code, and then say so).",
    ]
    for module in sorted(scores):
        score = scores[module]
        if score.total:
            lines.append(f"{module} {max(0, math.floor(score.percent) - MARGIN)} {score.total}")
    return "\n".join(lines) + "\n"


def parse_group(text: str) -> tuple[int, int]:
    """'K/N' -> (K, N), with 1 <= K <= N."""
    try:
        k, n = (int(part) for part in text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected K/N, like 2/4: {text}") from None
    if not 1 <= k <= n:
        raise argparse.ArgumentTypeError(f"K must be from 1 to N: {text}")
    return k, n


def parser() -> argparse.ArgumentParser:
    """The command line's options (see the module docstring)."""
    ap = argparse.ArgumentParser(usage=__doc__.split("\n\n")[1] if __doc__ else None, add_help=False)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--floors", action="store_true")
    mode.add_argument("--group", type=parse_group)
    mode.add_argument("--combine", action="store_true")
    ap.add_argument("--min-score", type=float, default=0.0)
    ap.add_argument("--save", type=Path)
    ap.add_argument("names", nargs="*")
    return ap


def main(argv: list[str]) -> int:
    """The command line (see the module docstring)."""
    try:
        a = parser().parse_args(argv[1:])
    except SystemExit:
        return 2
    if a.floors:
        print(floors_text(load_scores([Path(n) for n in a.names]) if a.names else last_run_scores()), end="")
        return 0
    floors = read_floors()
    if a.group:
        modules = all_modules()
        k, n = a.group
        print("\n".join(groups(modules, {m: weight(m, floors) for m in modules}, n)[k - 1]))
        return 0
    if not a.names:
        print(__doc__)
        return 2
    scores = load_scores([Path(name) for name in a.names]) if a.combine else run_scores(a.names)
    failures = check(scores, a.min_score, floors)
    if a.save:
        save_scores(scores, a.save)
    for reason in failures:
        print(f"FAIL: {reason}")
    print("List the survivors with `mutmut results`, show one with `mutmut show <name>`.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
