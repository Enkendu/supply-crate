#!/usr/bin/env python3
"""Build ark-settings-editor.html from editor/template.html + editor/catalog.txt.

    python3 editor/build.py          # writes ark-settings-editor.html in the repo root
    python3 editor/build.py --check  # exit 1 if the committed HTML is out of date

catalog.txt format (one setting per line, '|' separated):
    key | file | category | label | type | default | min | max | step | help
    file: G = GameUserSettings.ini [ServerSettings], M = Game.ini [/script/shootergame.shootergamemode],
          GM = both, G:<Section> = GameUserSettings.ini [<Section>]
    type: b = on/off, n = decimal, i = whole number, s = text, p = password
"""

import json
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "ark-settings-editor.html")


def load_catalog():
    rows, seen = [], set()
    with open(os.path.join(HERE, "catalog.txt"), encoding="utf-8") as f:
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


def build():
    tpl = Path(os.path.join(HERE, "template.html")).read_text(encoding="utf-8")
    if tpl.count("/*CATALOG*/[]") != 1:
        sys.exit("template.html must contain the /*CATALOG*/[] placeholder exactly once")
    return tpl.replace("/*CATALOG*/[]", json.dumps(load_catalog(), ensure_ascii=False))


if __name__ == "__main__":
    html = build()
    if "--check" in sys.argv:
        same = os.path.exists(OUT) and Path(OUT).read_text(encoding="utf-8") == html
        print(
            "ark-settings-editor.html is up to date"
            if same
            else "ark-settings-editor.html is OUT OF DATE: run python3 editor/build.py"
        )
        sys.exit(0 if same else 1)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {OUT} ({len(html):,} bytes, {len(load_catalog())} settings)")
