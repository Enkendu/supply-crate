# Instructions for AI coding assistants

Read this before changing anything in Supply Crate. It applies in every new chat or session.

## Stay on track
1. Read `ROADMAP.md`, section **"Current focus: code quality"**. Those six steps are the plan, **in that order**.
   Find the first step that is not marked ✅ and work on that one.
2. Do not start new features, redesigns or unrelated clean-ups while that list is unfinished, unless the maintainer
   asks for them in so many words. If you notice something else worth doing, mention it in one line and carry on.
3. One step at a time, in small commits. Behaviour must not change during the code-quality steps.
4. When a step is done, mark it ✅ in `ROADMAP.md` in the same commit, so the next session knows where things stand.

## Every change
- All tests pass: `python3 -m unittest` in the repo folder (Python's built-in runner; `python3 -m pytest` works too).
- `ruff format .` and `ruff check .` are clean (settings in `pyproject.toml`; GitHub checks both).
- `mypy` is clean (settings in `pyproject.toml`; GitHub checks it). Prefer a precise type to `Any`; where mypy
  can't follow code that is right, use `# type: ignore[code]  # why`, never a bare ignore.
- If you touched `editor/`, rebuild with `python3 editor/build.py`; GitHub checks it with `--check`. Format the
  JavaScript and CSS with `npx prettier --write editor/` (settings in `.prettierrc.json`).
- New or changed code: type hints and a docstring on public functions, descriptive names, short functions,
  ruff-clean, and a test.
- Running Supply Crate needs only Python's standard library, Bash and Docker. Development tools (ruff, pytest, a
  type checker) are fine; runtime dependencies are not, unless the maintainer agrees.

## Never
- Weaken the safety rules in `ROADMAP.md` ("Safety rules (non-negotiable)") or the README. Never risk a world save.
- Commit game files, save files, server folders, `server.env`, passwords, tokens or real player IDs.
- Put personal data in the repo: real server names, home paths, email addresses, time zones. Use neutral examples.
- Bundle data from the ARK wiki or other sources with non-commercial or share-alike licenses.
