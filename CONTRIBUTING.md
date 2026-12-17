# Contributing to Supply Crate

Supply Crate needs only Python's standard library, Bash and Docker. The tools below (ruff, mypy, coverage.py, pytest, mutmut, and Node.js for ESLint,
Stylelint, html-validate, Prettier and the TypeScript checker)
are for development only. Please read [AGENTS.md](AGENTS.md) too: its rules apply to people as well.

Start with [docs/architecture.md](docs/architecture.md) (the parts and how a request flows), the HTTP API in
[docs/api.md](docs/api.md), and the big choices in [docs/decisions/](docs/decisions/).

## Code layout

```
ark-server-manager/
    ark-manager.py                  starts the manager (same as python3 -m supply_crate)
    supply_crate/                   the Python code
        manager.py                  starts the web server (command line, Discord bot, scheduler)
        settings.py                 every folder, port, address and environment variable, read in one place
        web/                        the web server: app.py (the App: what the handlers share, made once at
                                    start), base.py (HTTP, routing, the page), errors.py (request errors and
                                    their HTTP status), security.py (headers, same-origin check), jobs.py (each
                                    server's job), discovery.py (server folders, containers), players.py (RCON),
                                    logstream.py (live log), host.py (what the scheduler uses)
            handlers/               the JSON API, one module per area (servers, files, backups, mods, ...)
        interfaces.py               small interfaces for Docker, RCON, Discord, Steam and the clock
        rcon.py                     talks to a server over RCON
        control.py                  safe start and stop of one server folder (warning, save, forced stop)
        dockercli.py                the docker commands the scheduler and control.py use
        backups.py                  list / create / restore world and settings backups
        launchline.py               launch line view and the save-format check
        newserver.py, worlds.py     new servers, removing servers, importing worlds
        scheduler/                  the scheduler thread and its parts (store, alerts, restarts, updates,
                                    crash guard, job following)
        schedules.py                the schedule rules and data, and the restart job
        gamedata.py                 item names, normal recipes and stack sizes from the game files
        workshop.py                 Steam Workshop details and search
        discordbot.py               the Discord bot: settings, Bot and Runner; its parts are discordapi.py
                                    (Discord's API), discordgateway.py (the connection), discordcommands.py
                                    (the slash commands)
    ark-settings-editor.html        the web page (built from editor/)
    editor/                         the page's source: index.html, style.css, js/, catalog.txt, build.py
    scripts/start.sh, stop.sh       wrappers for control.py, called by every server folder's start.sh / stop.sh
    scripts/check.sh                every check and the tests, as GitHub runs them
    scripts/install-hooks.sh        optional: git runs the checks before each commit and push (.githooks/)
    scripts/api_docs.py             writes docs/api.md from the route table
    scripts/find_duplicates.py      finds repeated code (see "Don't repeat yourself" below)
    docs/                           architecture, the HTTP API, running in Docker, decision records, the screenshot
    docker/                         the optional container for the manager (Dockerfile, compose.yaml, manager.sh)
    templates/server/               starting point for a new server folder
    tests/                          the tests, with fakes for Docker, RCON, Discord and Steam
```

The manager finds servers in `ArkServers/Servers/` (or `ArkServers/` if there is no `Servers` folder); `--root` or
`ARK_SERVERS_ROOT` overrides that. Every environment variable is listed at the top of `supply_crate/settings.py`. Each server runs the [hermsi/ark-server](https://hub.docker.com/r/hermsi/ark-server)
image (arkmanager inside).

## The manager

A request to the manager is a method on a handler class in `supply_crate/web/handlers/<area>.py` plus a line in
that module's `ROUTES`:

```python
Route("GET", SERVER + r"/backups", BackupHandlers.list_backups, server=True)
```

The handler's docstring says what the request does in one line; `docs/api.md` is written from it
(`python3 scripts/api_docs.py`, checked by `scripts/check.sh`). A handler answers with `self.send_json(200, ...)`
and refuses with an error from `web/errors.py` (`raise NotFoundError("Unknown backup")`), never by writing an
error answer itself. Anything slow or risky (start, stop, backups, imports) runs as the server's job
(`self.start_job(...)`), never inside the request. Code that talks to Docker, RCON, Discord, Steam or the clock
gets it as an argument (the protocols in `interfaces.py`), so tests can hand in fakes. Log with
`logging.getLogger(__name__)`; folders and environment variables come from `load_settings()`.

## The web page

The settings list is `editor/catalog.txt`, one setting per line:

```
key|file|category|label|type|default|min|max|step|help
TamingSpeedMultiplier|G|Taming & Breeding|Taming speed|n|1|0|50|0.5
```

`file`: `G` GameUserSettings.ini `[ServerSettings]`, `M` Game.ini, `GM` both, `G:Section` another GameUserSettings
section. `type`: `b` on/off, `n` decimal, `i` whole number, `s` text, `p` password.

The JavaScript in `editor/js/` is one ES module per area: each imports what it uses from the others
(`import { html } from './html.js';`) and exports what they use. `index.html` loads the entry module, `startup.js`,
which imports every page; the build joins the modules into one `<script type="module">` in the order a browser runs
them (only the plain `import { ... } from './x.js'` and `export function/const/class` forms; see `build.py`). Only
`startup.js` runs code when it loads: the other modules declare things and export an `init...()` function that
`startup.js` calls (ESLint checks this). Served by any web server, `editor/index.html` also runs unbuilt. HTML is only ever set with
`` setHtml(el, html`...`) ``: the `html` tag escapes every `${value}`; `raw()` is for trusted markup only
(ESLint refuses a direct `innerHTML =`). Parts the pages share (re-render, page links, search boxes, pickers) are
in `components.js`. Each page keeps its own data in its module; only what several modules need is shared:
the open server and files in `state` (`state.js` lists who changes what), the game data in `game-data.js` and the
worlds to import in `worlds.js`, each read through small functions. Questions to the user go through `dialog.js` (`await askToConfirm('...')`, `askForText`; ESLint refuses the browser's `confirm()` / `prompt()` / `alert()`). Requests to the manager go through `api.js` (`` apiGet(apiPath('servers', id, 'files')) ``,
`apiPost`, `apiPut`). Each page ends with `registerPage({...})` (see `pages.js`): the menu, page switching and links
come from there, so a new page is one new file whose `init...()` registers it, called from `startup.js`. The code stays
plain JavaScript, with types in JSDoc comments (`@param`, `@returns`, `@typedef`): every exported function has them,
and shared types such as `Page`, `Setting`, `GameData` and `Html` sit next to their owner and are imported with
`/** @import { Html } from './html.js' */`. `npm run typecheck` checks them with the TypeScript compiler (settings in
`tsconfig.json`, strict mode). Elements are found with `$(selector)` and `$$(selector)` from `state.js`, which the type check knows
(ESLint refuses a direct `querySelector`); `$must(selector)` is for an element that is always there and throws if
it isn't. Open files are read with `openFile('M')` and the open server with `openServerId()`; an error caught as
`unknown` becomes text with `errorMessage(err)`. All modules are joined into one script, so top-level names must be
unique across `editor/js/`. Functions stay short and simple, as in the Python code: ESLint fails on
more than 60 lines, a complexity over 10, more than 4 parameters or more than 4 levels of nesting; split such a
function into named steps. Tests are in `tests/js/` and `tests/browser/` (see Tests below). Looks live in `style.css`, never in `style=""`: colours, spacing (`--space-N`) and corner radii
(`--radius-N`) come from the custom properties at its top, small layout helpers (`mt-8`, `grow`, `hstack`, …) sit at
its end, and class names are kebab-case (Stylelint and ESLint check all of this). After
editing anything in `editor/`:

```bash
npx prettier --write editor/     # format the JavaScript and CSS
python3 editor/build.py          # rebuild ark-settings-editor.html (commit both)
```

## Tests

Python's built-in unittest, nothing to install. Fakes stand in for Docker, RCON, Discord and Steam (and
`ARK_PROC` for `/proc`), and the tests never touch your real settings folder.

```bash
python3 -m unittest                          # everything (about two minutes)
python3 -m unittest -v tests.test_backups    # one file
python3 -m tests.shuffled                    # everything in a random order (its seed is printed first)
python3 -m tests.shuffled --seed 42          # the same order again, to repeat a failure
```

A failure names the check that failed and the test carries on, so one run shows every failed check.
`python3 -m pytest` runs the same tests.

Every test sets up what it needs (in `setUp` or with a helper) and passes on its own and in any order: never rely on
another test having run first. `scripts/check.sh` and GitHub run the tests shuffled, so a test that depends on the
order fails there; run it again with the printed seed.

Test coverage ([coverage.py](https://coverage.readthedocs.io/), `pipx install coverage`; settings in
`pyproject.toml`) also counts the code that tests run as a separate Python process, such as the manager:

```bash
coverage run -m tests.shuffled && coverage combine && coverage report    # coverage html: a page per file in htmlcov/
```

GitHub fails the run when the total drops below the minimum in `pyproject.toml` (`fail_under`). `npm test` measures
the JavaScript tests' coverage of `editor/js/` too and fails below the minimums in `package.json` ("test"); each
module runs as its own file there (`runEditorCode` in `tests/js/editor-source.mjs`), so the report names its lines.
Raise a minimum when tests are added; never lower one to let a change in.

The page's JavaScript has two kinds of tests, both with Node's built-in test runner:

```bash
npm test                 # tests in tests/js/: unit tests, then the whole page in jsdom (clicks, fields, dialogs)
npm run test:browser     # opens every page in Firefox or Chrome: fails on console errors and accessibility problems
```

The unit tests run each module's code the way the page has it (`tests/js/editor-source.mjs`), with small stubs for
the rest. The `dom-*.test.mjs` tests load the whole page into [jsdom](https://github.com/jsdom/jsdom) (a
development tool only) against the browser test's fake manager, then click buttons, type into fields and answer
the page's questions with the helpers in `tests/js/dom-page.mjs` (`open`, `click`, `type`, `answer`, `toast`…),
and check the files or requests that result. Test a new page or button there. With `openEditorPage({ views: t })`
every view a test sees (the page, the message at the bottom, an open question) is also compared with the one saved
in the test's `.snapshot` file, with the page's clock stopped and its random numbers repeating, so any change to
what a page shows is noticed. A view is saved whole, or, when that is shorter, as its line differences from the
opening page or from one of the test's earlier views (a heading like `(view 3, changed:`, then `@@` parts with `-`
and `+` lines; `tests/js/view-diff.mjs`) or as `(view 2, unchanged)`, so each page is saved about once. When you change a page on purpose, run
`npm run test:update-snapshots` and check the `.snapshot` diff before committing it. The browser test (`tests/browser/`) serves the built page with a fake manager that answers with made-up
servers and game data, clicks every page in the menu (through the manager, then with files from this PC) and checks
the server log. On every page it runs [axe-core](https://github.com/dequelabs/axe-core) against the WCAG 2.1 AA
rules: give each new control a name (`<label>` or `aria-label`), each button `type="button"`, and an icon-only
button an `aria-label`. It finds Firefox or Chrome on its own (or set `SUPPLY_CRATE_TEST_BROWSER` to the program) and is
skipped when there is none; GitHub runs it in Chrome.

Mutation testing checks the tests themselves: [StrykerJS](https://stryker-mutator.io/) (a development tool only)
makes thousands of small changes to `editor/js/` one at a time (a `<` becomes `<=`, a condition `true`, a text
empty) and runs the tests that reach that line; a change no test notices "survives" and shows a missing check.

```bash
npm run test:mutation                                # every module, about 2.5 hours on 16 cores
npx stryker run --mutate editor/js/ini-files.js      # one module, a few minutes
```

The report is `reports/mutation/index.html` (each surviving change in its place); `--incremental` (on by default
in `stryker.config.json`) retests only what changed since the last run. It fails when the score drops below the
minimum in `stryker.config.json` ("thresholds" "break"): raise it with the tests, as with coverage. When a module
changes, kill its new survivors with a test, or explain in a `// Stryker disable next-line <mutator>: why` comment
why the change cannot matter.

The Python package has the same check with [mutmut](https://github.com/boxed/mutmut) (a development tool only;
settings in `pyproject.toml`, `[tool.mutmut]`). It copies the repo into `mutants/`, changes `supply_crate/` there one
mutant at a time and runs, with pytest, the tests that call the changed function. Install mutmut and pytest with
`requirements-dev.txt` (in a venv, whose `bin` must come first on `PATH`: the tests start the manager and the tools
as `python3`).

```bash
scripts/mutation-python.sh                           # every module, about 35 minutes on 20 cores
scripts/mutation-python.sh supply_crate/rcon.py      # one module (the first run also runs all tests twice)
mutmut results                                       # the survivors; `mutmut show <name>` shows one
```

Every run fails when a module it tested is under its floor in `scripts/mutation-floors.txt`, and a run of every
module also fails below `MIN_SCORE` in the script (59% now: 60.4% measured on GitHub on 2026-12-17). GitHub tests the
modules a push or pull request changes (when there are 3 or fewer), and every module each Sunday or when the
mutation workflow is started by hand. That run is split over 4 machines (`scripts/mutation-python.sh --group K/4`:
groups of about the same number of mutants, from the counts in the floors file); a last job joins their counts
(`--combine`) and checks `MIN_SCORE`. After tests that raise scores, start that run by hand, download its
`mutation-scores-1` to `4` artifacts and rewrite the floors (and counts) from them with `python3
scripts/mutation_scores.py --floors scores-*.json > scripts/mutation-floors.txt` (2 points under each score), then
raise `MIN_SCORE`; never lower them to let a change in. Take them from GitHub's run, not a local one: some modules
score a little lower there, and GitHub is where they are enforced.

A function the tests only reach through a manager or tool they start as a separate process counts as "no tests"
(missed): mutmut can only see which test calls what inside the test process. So test request handlers with
`tests/support.py`'s `InProcessManager` (the App and handlers on a thread in the test process) and the
command-line tools with `run_main(module, *args)` (their `main()`, output caught), not by starting
`ark-manager.py` or `python3 -m supply_crate.…`.

## Don't repeat yourself

When two places need the same logic, write it once and call it from both (shared page helpers are in
`editor/js/components.js` and `state.js`; the manager's in the module that owns the data). `scripts/check.sh` runs
`python3 scripts/find_duplicates.py`, which fails when 6 or more lines of code (not counting blank lines, comments
and imports) appear twice in the package, the editor's JavaScript and CSS or the scripts. Copies that only look
alike and would change for different reasons may stay: list the key it prints in `scripts/duplicates-allowed.txt`
with the reason. The tests are not checked: each spells out its case.

## Before committing

```bash
scripts/check.sh          # every check and the tests, exactly as GitHub runs them
scripts/check.sh --fix    # format the Python, JavaScript and CSS first
scripts/check.sh --quick  # all but the browser test and the Python tests (a few seconds)
```

It needs ruff, mypy and coverage.py (the versions in `requirements-dev.txt`), Node.js (run `npm ci` once; tool versions
are pinned in `package.json`) and ShellCheck (from your package manager). GitHub runs the same script on every
push, and the tests also on the oldest and newest supported Python versions. It also checks the Dockerfile with
[hadolint](https://github.com/hadolint/hadolint), builds the manager's image and checks `docker/compose.yaml`. The
workflow may only read the repository, and each action in it is pinned to a commit hash (with its version in a
comment). Dependabot (`.github/dependabot.yml`) opens pull requests every Monday that update the actions (hash and
comment), the npm tools, the Python tools and the manager image's base: one per kind for the minor and patch
updates, and one per major update, which can change a tool's rules. The checks run on them as on any pull
request; read the tool's changelog before merging a major one. A second workflow (`audit.yml`) looks for known
vulnerabilities in the development tools with `npm audit` and [pip-audit](https://github.com/pypa/pip-audit): when
`package.json`, `package-lock.json` or `requirements-dev.txt` change, and every Monday. The Python tools' versions
are in `requirements-dev.txt`.

To have git run them for you, run `scripts/install-hooks.sh` once (optional): then every commit runs the quick
checks and every push runs all of them, and either stops if something fails. `--no-verify` skips them once;
`scripts/install-hooks.sh --off` turns them off. The hooks check the files as they are in the folder, including
changes you haven't staged.

## Versions and releases

Versions follow [Semantic Versioning](https://semver.org/); the number lives in `pyproject.toml`. Note anything users
will notice in `CHANGELOG.md` under "Unreleased" as you go. To make a release:

1. Move the "Unreleased" notes into a new section with the version and date, and update the links at the bottom.
2. Set the same version in `pyproject.toml` and commit both.
3. Tag the commit (`git tag -a v0.3.0 -m "Supply Crate 0.3.0"`), push the tag, and make a GitHub release from it
   with that version's changelog section as the notes.

Editors read `.editorconfig` for the basic style (UTF-8, LF line endings, spaces, final newline).
