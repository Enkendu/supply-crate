# 3. The page is one file

Status: accepted (recorded 2026-12-06)

## Context

The settings editor is a fairly big page: dozens of settings pages, editors for crafting costs, loot crates and
dino spawns, and the server tools. It has to be served by a manager that has no web framework (decision 1), work
without the internet, and also be useful on its own for editing INI files on a PC without the manager.

## Decision

The page's source is split into readable pieces (`editor/index.html`, `style.css`, one JavaScript module per area
in `editor/js/`, and the settings list `catalog.txt`). `editor/build.py` joins them into one file,
`ark-settings-editor.html`, which is committed next to the source. The manager serves only that file. No
JavaScript framework and no bundler: plain JavaScript in ES modules, with types in JSDoc comments.

## Consequences

- The manager serves one file and needs no static-file handling; the page loads nothing from the internet.
- The built file can be opened straight from disk to edit INI files from the PC (the page's file mode).
- Because the script and style are inside the page, its Content-Security-Policy allows exactly those, by hash.
- Every change in `editor/` needs a rebuild, and the built file is committed: `python3 editor/build.py --check`
  (in `scripts/check.sh`) fails when they differ. The build understands only the plain `import { ... } from
  './x.js'` and `export function/const/class` forms.
