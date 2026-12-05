#!/usr/bin/env python3
"""Build ark-settings-editor.html from the files in editor/.

    python3 editor/build.py          # writes ark-settings-editor.html in the repo root
    python3 editor/build.py --check  # exit 1 if the committed HTML is out of date

Sources:
    index.html    the page skeleton. It links style.css and lists the JavaScript files in load order with
                  <script src="js/..."></script> tags, one per line, next to each other.
    style.css     inlined in place of the <link rel="stylesheet" href="style.css"> tag.
    js/*.js       joined, in the order index.html lists them, into one <script> block. They share one scope,
                  exactly as if they were one file, so a function in one file can call a function in another.
    catalog.txt   the settings list, inserted in place of the /*CATALOG*/[] placeholder in the JavaScript (a space
                  before [] is fine).

catalog.txt format (one setting per line, '|' separated):
    key | file | category | label | type | default | min | max | step | help
    file: G = GameUserSettings.ini [ServerSettings], M = Game.ini [/script/shootergame.shootergamemode],
          GM = both, G:<Section> = GameUserSettings.ini [<Section>]
    type: b = on/off, n = decimal, i = whole number, s = text, p = password
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "ark-settings-editor.html"
STYLE_TAG = '<link rel="stylesheet" href="style.css">'
SCRIPT_TAG = re.compile(r'^<script src="(js/[a-z0-9-]+\.js)"></script>$')
CATALOG_PLACEHOLDER = re.compile(r"/\*CATALOG\*/ ?\[\]")  # a formatter may add the space


def load_catalog() -> list[dict[str, str]]:
    """Read catalog.txt into a list of settings, one dict per line, with short keys the page expects."""
    rows, seen = [], set()
    with open(HERE / "catalog.txt", encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            k, fl, cat, label, t, d, mn, mx, st, h = (line.split("|") + [""] * 10)[:10]
            if not k or not label or t not in ("b", "n", "i", "s", "p"):
                sys.exit(f"catalog.txt line {n}: needs key, label and a type of b/n/i/s/p")
            if k.lower() in seen:
                sys.exit(f"catalog.txt line {n}: duplicate key {k}")
            seen.add(k.lower())
            rows.append({"k": k, "f": fl, "c": cat, "l": label, "t": t, "d": d, "mn": mn, "mx": mx, "st": st, "h": h})
    return rows


def inline_scripts(lines: list[str]) -> list[str]:
    """Replace the run of <script src="js/..."> lines with one <script> block holding those files, in order."""
    found = [i for i, line in enumerate(lines) if SCRIPT_TAG.match(line.strip())]
    if not found:
        sys.exit('index.html lists no <script src="js/..."></script> files')
    first, last = found[0], found[-1]
    if found != list(range(first, last + 1)):
        sys.exit("index.html: the <script src=...> lines must be next to each other")
    listed = [SCRIPT_TAG.match(lines[i].strip()).group(1) for i in found]  # type: ignore[union-attr]  # found holds matching lines
    on_disk = sorted(f"js/{p.name}" for p in (HERE / "js").glob("*.js"))
    if sorted(listed) != on_disk:
        sys.exit(f"index.html must list every file in editor/js exactly once. Listed: {listed}, on disk: {on_disk}")
    code = "\n".join((HERE / name).read_text(encoding="utf-8").rstrip("\n") for name in listed)
    return [*lines[:first], "<script>", code, "</script>", *lines[last + 1 :]]


def build() -> str:
    """Return the finished single-file page."""
    lines = (HERE / "index.html").read_text(encoding="utf-8").rstrip("\n").split("\n")
    if [line.strip() for line in lines].count(STYLE_TAG) != 1:
        sys.exit(f"index.html must contain {STYLE_TAG} exactly once, on its own line")
    css = (HERE / "style.css").read_text(encoding="utf-8").rstrip("\n")
    lines = [f"<style>\n{css}\n</style>" if line.strip() == STYLE_TAG else line for line in lines]
    page = "\n".join(inline_scripts(lines)) + "\n"
    if len(CATALOG_PLACEHOLDER.findall(page)) != 1:
        sys.exit("the JavaScript must contain the /*CATALOG*/[] placeholder exactly once")
    catalog = json.dumps(load_catalog(), ensure_ascii=False)
    return CATALOG_PLACEHOLDER.sub(lambda _: catalog, page)


def main() -> None:
    """Write the built page, or with --check, report whether the committed one is up to date."""
    html = build()
    if "--check" in sys.argv:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == html
        print(
            "ark-settings-editor.html is up to date"
            if same
            else "ark-settings-editor.html is OUT OF DATE: run python3 editor/build.py"
        )
        sys.exit(0 if same else 1)
    OUT.write_text(html, encoding="utf-8")
    print(f"Wrote {OUT} ({len(html):,} bytes, {len(load_catalog())} settings)")


if __name__ == "__main__":
    main()
