# Instructions for AI coding assistants

Read this before changing anything in Supply Crate. It applies in every new chat or session.

## Stay on track
1. No current list: "Features 3" in `ROADMAP.md` and the earlier lists (features, "Features 2", code quality plans
   1 to 3) are all done, and their standards apply to everything new (see "Every change" below). When the
   maintainer picks new work, it goes in `ROADMAP.md` as a numbered list, done in the order given, one item at a
   time, each marked ✅ when done.
2. Work on what the maintainer asks for. Do not start new features, redesigns or unrelated clean-ups on your own;
   if you notice something worth doing, mention it in one line and carry on.
3. One change at a time, in small commits. A tidy-up must not change behaviour; a fix or feature says what changes.
4. When a `ROADMAP.md` item is done, mark it ✅ there in the same commit, so the next session knows where things stand.

## Every change
- `scripts/check.sh` passes: it runs everything below, the same as GitHub.
- All tests pass: `python3 -m unittest` in the repo folder (Python's built-in runner; `python3 -m pytest` works too),
  and in a random order (`python3 -m tests.shuffled`): every test sets up its own state, never relying on another.
- `ruff format .` and `ruff check .` are clean (settings in `pyproject.toml`; GitHub checks both).
- `mypy` is clean (settings in `pyproject.toml`; GitHub checks it). Prefer a precise type to `Any`; where mypy
  can't follow code that is right, use `# type: ignore[code]  # why`, never a bare ignore.
- If you touched `editor/`, rebuild with `python3 editor/build.py`; GitHub checks it with `--check`. Format the
  JavaScript and CSS with `npx prettier --write editor/` (settings in `.prettierrc.json`), and keep `npm run lint`
  (ESLint, Stylelint, html-validate, Prettier), `npm run typecheck`, `npm test` and `npm run test:browser` clean. Set HTML only with
  `` setHtml(el, html`...`) ``. Give exported functions JSDoc types (`@param`, `@returns`). Every control needs an accessible name and every button a `type` (the browser test runs axe-core).
- Shell scripts: `set -euo pipefail`, a usage line, and `shellcheck -x scripts/*.sh templates/server/*.sh` clean.
- Don't repeat yourself: reuse or extract a shared function instead of copying code (`python3
  scripts/find_duplicates.py` fails on 6+ repeated lines; `scripts/duplicates-allowed.txt` lists the few kept on
  purpose, each with its reason).
- New or changed code: type hints and a docstring on public functions, descriptive names, short functions
  (at most 60 lines and complexity 10; page functions also at most 4 parameters and 4 levels deep: ruff and ESLint
  check this), ruff-clean, and a test. Data passed around inside the code gets a `TypedDict` (or a dataclass);
  `dict[str, Any]` only where JSON comes in or goes out.
- Errors: a request handler refuses with an error from `supply_crate/web/errors.py` (`raise NotFoundError(...)`),
  never by writing an error answer itself. The manager logs with `logging.getLogger(__name__)`, not `print`
  (command-line tools print their output); a broad `except Exception` logs with `logger.exception`.
- A new request: a handler method with a one-line docstring and a line in its module's `ROUTES`, then
  `python3 scripts/api_docs.py` (`docs/api.md` is written from them; check.sh fails if it is out of date). Read
  `docs/architecture.md` before changing how the parts fit together, and add a record in `docs/decisions/` for a
  new big choice.
- Folders, ports, addresses and environment variables come from `supply_crate/settings.py` (`load_settings()`);
  no other module reads `os.environ` or names those folders itself.
- Running Supply Crate needs only Python's standard library, Bash and Docker. Development tools (ruff, pytest, a
  type checker) are fine; runtime dependencies are not, unless the maintainer agrees.

## Never
- Weaken the safety rules in `ROADMAP.md` ("Safety rules (non-negotiable)") or the README. Never risk a world save.
- Commit game files, save files, server folders, `server.env`, passwords, tokens or real player IDs.
- Put personal data in the repo: real server names, home paths, email addresses, time zones. Use neutral examples.
- Bundle data from the ARK wiki or other sources with non-commercial or share-alike licenses.
