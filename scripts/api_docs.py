#!/usr/bin/env python3
"""Write docs/api.md, the manager's HTTP API, from its route table (supply_crate/web/handlers).

Usage (from the repo folder):
    python3 scripts/api_docs.py           write docs/api.md
    python3 scripts/api_docs.py --check   fail if docs/api.md isn't up to date (scripts/check.sh runs this)

Each route's line comes from its handler's docstring (first line), so a new request is documented by giving its
handler a docstring.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).absolute().parent.parent
sys.path.insert(0, str(REPO))

from supply_crate.web.base import Route  # noqa: E402  # the repo folder is on sys.path only from here
from supply_crate.web.handlers import ROUTES  # noqa: E402

OUT = REPO / "docs" / "api.md"

INTRO = """# The manager's HTTP API

The settings editor page talks to the manager with these requests. They answer JSON (except the page, the live log
and backup downloads) and are meant for the page and the Discord bot on the same PC, not as a public API: they may
change between versions.

- **Password:** when the manager runs with a password, every request needs it as HTTP Basic authentication (any
  user name); without it the answer is 401.
- **Changes** (PUT and POST) are refused with 403 when a browser marks them as coming from another website.
- **Errors** answer `{"error": "what went wrong"}`, sometimes with more fields (such as `"code"`), and a status:
  400 the request can't be done as asked, 404 unknown server or item, 409 it clashes with what is going on (a job
  is running, a file changed meanwhile), 429 too soon after the last one, 500 the manager couldn't do it, 502 Steam
  or the game server didn't answer, 503 that part of the manager isn't running. See `supply_crate/web/errors.py`.
- **Jobs:** start, stop, restart, backups, restores, imports and removals run in the background as the server's
  one job: the request answers 202 with the job, and `GET /api/jobs/{server}` follows it.
- `{server}` is a server's folder name, as `GET /api/servers` lists it.

This file is written by `scripts/api_docs.py` from the route table; don't edit it by hand.
"""


def readable_path(route: Route) -> str:
    """The route's path pattern as people write it: /api/servers/{server}/backups/{create|restore|delete}."""
    path = route.path.replace(r"/(?:index\.html)?", "/").replace(r"([^/]+)", "{server}")
    path = re.sub(r"\(([a-z|]+)\)", r"{\1}", path)
    if re.search(r"[\\()?*+\[\]^$]", path):
        raise ValueError(f"Can't write {route.path} as a readable path: teach readable_path() its pattern.")
    return path


def summary(route: Route) -> str:
    """The first line of the route handler's docstring."""
    doc = (route.handler.__doc__ or "").strip()
    if not doc:
        raise ValueError(f"{route.handler.__qualname__} has no docstring: say what the request does.")
    return doc.splitlines()[0]


def cell(text: str) -> str:
    """TEXT for a Markdown table cell: a | (even inside `code`) would end the cell."""
    return text.replace("|", "\\|")


AREAS = {  # handler module -> heading
    "base": "The page",
    "servers": "Servers and jobs",
    "files": "Settings files",
    "presets": "Settings presets",
    "logs": "Server log",
    "players": "Players and RCON",
    "backups": "Backups",
    "worlds": "New servers, world import, removal",
    "clusters": "Clusters",
    "gamedata": "Launch line and game data",
    "mods": "Mods and the Steam Workshop",
    "discord": "Discord bot",
    "schedules": "Schedules and alerts",
    "resources": "Disk and memory",
}


def area(route: Route) -> str:
    """The heading for the route's handler module (see AREAS)."""
    module = route.handler.__module__.rsplit(".", 1)[-1]
    if module not in AREAS:
        raise ValueError(f"New handler module {module}: give it a heading in AREAS.")
    return AREAS[module]


def render(routes: list[Route]) -> str:
    """docs/api.md: the introduction, then one table per handler module, in route-table order."""
    out = [INTRO]
    sections: dict[str, list[Route]] = {}
    for r in routes:
        sections.setdefault(area(r), []).append(r)
    for name, rs in sections.items():
        out += [f"\n## {name}\n", "| Request | What it does |", "|---|---|"]
        out += [f"| `{cell(r.method + ' ' + readable_path(r))}` | {cell(summary(r))} |" for r in rs]
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    """Write docs/api.md, or with --check say whether it is up to date; returns the exit code."""
    text = render(ROUTES)
    if argv[1:] == ["--check"]:
        if OUT.is_file() and OUT.read_text(encoding="utf-8") == text:
            return 0
        print("docs/api.md is out of date: run python3 scripts/api_docs.py")  # noqa: T201  # a command-line tool
        return 1
    if argv[1:]:
        print(__doc__)  # noqa: T201  # a command-line tool
        return 2
    OUT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
