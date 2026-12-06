# 1. Python's standard library only

Status: accepted (recorded 2026-12-06)

## Context

Supply Crate runs on the home PC that hosts the game servers. The people who run it are players, not Python
developers: anything that has to be installed with pip (and kept working through Python and distribution upgrades)
is a reason for it to break or not be tried at all. The servers themselves already need Docker.

## Decision

Running Supply Crate needs nothing but Python 3.10 or newer with its standard library, Bash and Docker. No
third-party Python packages, no web framework, no database. Development tools (ruff, mypy, coverage.py, Node.js
for the page's checks) are fine, because only people changing the code need them.

## Consequences

- Install is `git clone` and `python3 ark-manager.py`; updates are `git pull`.
- The manager uses `http.server` (one thread per request), `json` files for its settings, `subprocess` for Docker
  and its own small RCON, WebSocket (for the Discord bot) and Unreal package readers (for the game data). These are
  written and tested here, and kept small.
- Type hints and the checks stand in for what a framework would enforce: routing is a table (`Route`), request
  errors are a small exception family, and the code that talks to Docker, RCON, Discord and Steam sits behind
  interfaces so it can be tested with fakes.
- A runtime dependency needs the maintainer's agreement first (see AGENTS.md).
