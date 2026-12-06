#!/usr/bin/env python3
"""Build ark-settings-editor.html from the files in editor/.

    python3 editor/build.py          # writes ark-settings-editor.html in the repo root
    python3 editor/build.py --check  # exit 1 if the committed HTML is out of date

Sources:
    index.html    the page skeleton. It links style.css and loads the entry module with one
                  <script type="module" src="js/startup.js"></script> line.
    style.css     inlined in place of the <link rel="stylesheet" href="style.css"> tag.
    js/*.js       ES modules. They are joined into one <script type="module"> block in the order a browser runs
                  them (each module after the modules it imports, starting from the entry module), with their
                  import lines and `export` keywords taken out. Every module must be reached from the entry
                  module, and two modules may not declare the same top-level name (they end up in one scope).
                  Only these forms are understood:
                      import { a, b } from './other.js';      (may span lines)
                      import './other.js';
                      export function / async function / class / const / let name ...
                  The entry module is the only one that runs code when it loads (ESLint checks this), so the
                  order doesn't matter. Served by any web server, index.html also runs unbuilt (without the
                  settings list; browsers don't load modules from file://), which helps while developing.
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
ENTRY_TAG = re.compile(r'^<script type="module" src="js/([a-z0-9-]+\.js)"></script>$')
IMPORT = re.compile(r"^import\s+(?:\{([^}]*)\}\s+from\s+)?'\./([a-z0-9-]+\.js)';[ \t]*\n?", re.M)
EXPORT = re.compile(r"^export (?=(?:async function|function|class|const|let) )", re.M)
DECLARED = re.compile(r"^(?:export )?(?:async )?(?:function\*?|class|const|let) +([A-Za-z_$][\w$]*)", re.M)
CATALOG_PLACEHOLDER = re.compile(r"/\*CATALOG\*/ ?\[\]")  # a formatter may add the space


def load_catalog() -> list[dict[str, str]]:
    """Read catalog.txt into a list of settings, one dict per line, with short keys the page expects."""
    rows, seen = [], set()
    with (HERE / "catalog.txt").open(encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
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


class Module:
    """One editor/js file: its code without import lines and export keywords, what it imports and declares."""

    def __init__(self, js_dir: Path, name: str) -> None:
        self.name = name
        text = (js_dir / name).read_text(encoding="utf-8")
        self.imports: list[tuple[str, list[str]]] = [
            (m.group(2), [n.strip() for n in (m.group(1) or "").split(",") if n.strip()]) for m in IMPORT.finditer(text)
        ]
        text = IMPORT.sub("", text)
        for line in text.split("\n"):
            if re.match(r"(import|export)\b", line) and not EXPORT.match(line):
                sys.exit(f"js/{name}: build.py doesn't understand this line: {line}")
        self.exports = set(DECLARED.findall("\n".join(m.group(0) for m in re.finditer(r"^export .*$", text, re.M))))
        self.declared = DECLARED.findall(text)
        self.code = EXPORT.sub("", text).strip("\n")


def load_modules(entry: str, js_dir: Path = HERE / "js") -> list[Module]:
    """Every module in js_dir reached from entry, in the order a browser runs them (each after what it imports).

    Exits with a message when an import can't work or when the modules can't share one scope.
    """
    modules: dict[str, Module] = {}
    order: list[Module] = []

    def visit(name: str, chain: tuple[str, ...]) -> None:
        if name in modules:
            return  # done, or in progress (an import cycle: the browser does the same)
        if not (js_dir / name).is_file():
            sys.exit(f"js/{chain[-1]} imports ./{name}, which doesn't exist")
        mod = modules[name] = Module(js_dir, name)
        for dep, names in mod.imports:
            visit(dep, (*chain, name))
            missing = [n for n in names if n not in modules[dep].exports]
            if missing:
                sys.exit(f"js/{name} imports {', '.join(missing)} from ./{dep}, which doesn't export it")
        order.append(mod)

    visit(entry, ())
    unused = sorted({p.name for p in js_dir.glob("*.js")} - set(modules))
    if unused:
        sys.exit(f"No module imports {', '.join(unused)} (the entry module is js/{entry})")
    owner: dict[str, str] = {}
    for mod in order:
        for n in mod.declared:
            if n in owner:
                sys.exit(f"js/{mod.name} and js/{owner[n]} both declare {n}: they share one scope in the page")
            owner[n] = mod.name
    return order


def inline_scripts(lines: list[str]) -> list[str]:
    """Replace the entry module's <script> line with one module <script> block holding every module, in order."""
    found = [i for i, line in enumerate(lines) if ENTRY_TAG.match(line.strip())]
    if len(found) != 1:
        sys.exit('index.html must load one entry module: <script type="module" src="js/startup.js"></script>')
    entry = ENTRY_TAG.match(lines[found[0]].strip()).group(1)  # type: ignore[union-attr]  # found holds a match
    code = "\n".join(mod.code for mod in load_modules(entry))
    return [*lines[: found[0]], '<script type="module">', code, "</script>", *lines[found[0] + 1 :]]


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
