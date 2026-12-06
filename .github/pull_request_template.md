## What and why

<!-- What does this change, and why? Link the issue or ROADMAP.md step if there is one. -->

## Kind of change

- [ ] Fix (says what changes)
- [ ] Feature (says what changes)
- [ ] Tidy-up (no change in behaviour)
- [ ] Documentation

## Checks

- [ ] `python3 -m unittest` passes
- [ ] `ruff format --check .`, `ruff check .` and `mypy` are clean
- [ ] If `editor/` changed: `npx prettier --check editor/` is clean and `python3 editor/build.py` was run (both
      files committed)
- [ ] New or changed code has type hints, docstrings on public functions and a test
- [ ] Tried on a real server, if it touches starting, stopping, saving, backups or settings files
- [ ] `CHANGELOG.md` updated under "Unreleased" for anything users will notice
- [ ] Nothing personal or secret in the change (server names, home paths, passwords, tokens, player IDs)
