#!/usr/bin/env python3
"""Find repeated code (DRY): the same run of lines in two places of Supply Crate's own code.

Usage: python3 scripts/find_duplicates.py [--min-lines N] [--all]

Lines are compared after taking out indentation, blank lines, comments and lines of only brackets, so a copy that
was re-indented or re-commented is still found. A run of at least N such lines (default 6) that appears more than
once is reported, unless it is listed in scripts/duplicates-allowed.txt with the reason it is kept. Exit code 1 when
something is reported. --all also lists the allowed ones.

Checked: the Python package, the editor's JavaScript and CSS, and the shell scripts. The tests are left out: a test
spells out each case on purpose.
"""

import argparse
import hashlib
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).absolute().parent.parent
SOURCES = [
    "supply_crate/**/*.py",
    "ark-manager.py",
    "editor/build.py",
    "editor/js/*.js",
    "editor/style.css",
    "scripts/*.py",
    "scripts/*.sh",
    "templates/server/*.sh",
    "docker/*.sh",
]
ALLOWED = REPO / "scripts" / "duplicates-allowed.txt"
DEFAULT_MIN_LINES = 6
COMMENT = {".py": "#", ".sh": "#", ".js": "//", ".css": "/*"}
TRIVIAL = re.compile(r"^[\s()\[\]{};,]*$")  # only brackets and separators: `)`, `});`, `],`
# Import lists: two modules that need the same names are not repeated logic. A bare name line (`  html,`) inside a
# multi-line import is dropped too, by IMPORT_CONTINUED.
IMPORT = re.compile(r"^(import |from \S+ import |} from )")
IMPORT_CONTINUED = re.compile(r"^[\w$]+(?: as [\w$]+)?,?$")


@dataclass(frozen=True)
class Line:
    """One meaningful line: its file, its line number there, and its text without indentation."""

    path: str
    number: int
    text: str


@dataclass(frozen=True)
class Clone:
    """A run of lines found in more than one place: where each copy starts and ends."""

    places: tuple[tuple[str, int, int], ...]
    lines: int
    text: str

    def key(self) -> str:
        """The allowlist key: a hash of the repeated text (stays the same when the lines move)."""
        return hashlib.sha256(self.text.encode()).hexdigest()[:12]


def meaningful_lines(path: Path) -> list[Line]:
    """The lines of PATH (a file in the repo) that count."""
    return lines_that_count(path.read_text(encoding="utf-8"), path.relative_to(REPO).as_posix())


def lines_that_count(source: str, rel: str) -> list[Line]:
    """The lines of SOURCE (the text of file REL) that count: no blank lines, comments, docstrings or imports."""
    suffix = Path(rel).suffix
    mark = COMMENT.get(suffix, "#")
    out: list[Line] = []
    in_doc = in_import = False
    for number, raw in enumerate(source.splitlines(), 1):
        text = raw.strip()
        if in_doc:  # inside a docstring until a line ends it
            in_doc = not text.endswith(('"""', "'''"))
            continue
        if suffix == ".py" and text.startswith(('"""', "'''")):
            in_doc = len(text) < 6 or not text.endswith(text[:3])
            continue
        if not text or text.startswith((mark, "*", "/*")):
            continue
        if in_import and IMPORT_CONTINUED.match(text):
            continue
        if IMPORT.match(text):
            in_import = text.endswith(("(", "{"))
            continue
        in_import = False
        if TRIVIAL.match(text):
            continue
        out.append(Line(rel, number, text))
    return out


def find_clones(files: dict[str, list[Line]], min_lines: int) -> list[Clone]:
    """Every run of at least MIN_LINES lines that appears more than once, each run as long as it goes."""
    windows: dict[tuple[str, ...], list[tuple[str, int]]] = defaultdict(list)
    for path, lines in files.items():
        for i in range(len(lines) - min_lines + 1):
            windows[tuple(line.text for line in lines[i : i + min_lines])].append((path, i))
    seen: set[tuple[str, int]] = set()
    clones: list[Clone] = []
    for starts in windows.values():
        if len(starts) < 2 or all(s in seen for s in starts):
            continue
        length = _common_length(files, starts, min_lines)
        for path, i in starts:
            seen.update((path, i + k) for k in range(length - min_lines + 1))
        first = files[starts[0][0]][starts[0][1] : starts[0][1] + length]
        places = tuple((path, files[path][i].number, files[path][i + length - 1].number) for path, i in sorted(starts))
        clones.append(Clone(places, length, "\n".join(line.text for line in first)))
    return sorted(clones, key=lambda c: (-c.lines, c.places))


def _common_length(files: dict[str, list[Line]], starts: list[tuple[str, int]], min_lines: int) -> int:
    """How far the copies starting at STARTS stay the same (at least MIN_LINES), without running into each other."""
    length = min_lines
    while True:
        nxt = []
        for path, i in starts:
            lines = files[path]
            nxt.append(lines[i + length].text if i + length < len(lines) else None)
        overlap = any(
            p1 == p2 and i1 < i2 < i1 + length + 1 for (p1, i1) in starts for (p2, i2) in starts if (p1, i1) != (p2, i2)
        )
        if None in nxt or len(set(nxt)) != 1 or overlap:
            return length
        length += 1


def allowed_keys() -> dict[str, str]:
    """{key: reason} from scripts/duplicates-allowed.txt ("<key>  <reason>" per line, # for comments)."""
    if not ALLOWED.is_file():
        return {}
    out = {}
    for raw in ALLOWED.read_text(encoding="utf-8").splitlines():
        entry = raw.split("#", 1)[0].strip()
        if entry:
            key, _, reason = entry.partition(" ")
            out[key] = reason.strip()
    return out


def main(argv: list[str]) -> int:
    """Report the repeated code; returns the exit code."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--min-lines", type=int, default=DEFAULT_MIN_LINES)
    ap.add_argument("--all", action="store_true", help="also list the allowed ones")
    a = ap.parse_args(argv)
    paths = sorted({p for pattern in SOURCES for p in REPO.glob(pattern) if p.is_file()})
    files = {p.relative_to(REPO).as_posix(): meaningful_lines(p) for p in paths}
    allowed = allowed_keys()
    clones = find_clones(files, a.min_lines)
    bad = [c for c in clones if c.key() not in allowed]
    for c in clones if a.all else bad:
        note = f"  (allowed: {allowed[c.key()]})" if c.key() in allowed else ""
        print(f"{c.key()}  {c.lines} lines, {len(c.places)} copies{note}")
        for path, first, last in c.places:
            print(f"    {path}:{first}-{last}")
    unused = sorted(set(allowed) - {c.key() for c in clones})
    for key in unused:
        print(f"{key}  is in {ALLOWED.name} but no longer repeated: take it out")
    total = sum(len(lines) for lines in files.values())
    print(f"{len(bad)} repeated runs of {a.min_lines}+ lines ({len(clones) - len(bad)} allowed) in {len(files)} files")
    print(f"({total} meaningful lines).")
    return 1 if bad or unused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
