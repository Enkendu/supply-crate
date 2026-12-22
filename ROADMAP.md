# Roadmap

Supply Crate: a free, self-hosted web app for running **ARK: Survival Evolved** dedicated
servers on Linux with Docker ([hermsi/ark-server](https://hub.docker.com/r/hermsi/ark-server), arkmanager inside).
The goal is a complete server manager as a web page you can open from any PC or phone.

This is a living document: ✅ = done, **bold** = being worked on next.

## Features 3 (done)

**All four are done (2026-12-22).**

Four features picked by the maintainer (2026-12-22), **in this order**, one at a time. Each: its own commit(s),
tests, all checks pass, a CHANGELOG note, and marked ✅ here with a short "_Done:_" note.

1. ✅ **Ban list.** On Players & console, everyone banned on the server (from the game's ban list), with names where
   the player history knows them, and an Unban button for each (asks first, written to manager-admin.log).
   _Done:_ the game writes data/server/ShooterGame/Binaries/Linux/BanList.txt ("<ID>," lines; checked on a real
   server with a made-up ID, banned and unbanned at once); web/player_lists.read_bans, editor/js/player-lists.js
   (Unban while the server runs, through the existing unban request).
2. ✅ **Preset calendar.** Per server, a planned switch to a preset and back (for example "Breeding weekend" Friday
   18:00 to Monday 06:00), every week or once on a date, through the one-click switch and switch back (backup and
   checks as usual). New settings apply at a restart, so each plan says either "at the next scheduled restart" or
   "restart at the switch time" (the normal safe restart with its in-game countdown). The Schedules page lists the
   upcoming switches. If the settings were edited by hand since the switch, the switch back is skipped with an
   alert instead.
   _Done:_ Schedules page section (editor/js/preset-calendar.js); supply_crate/presetswitch.py writes the switch
   (supply_crate/inifile.py, the page's INI rules), scheduler/presetcalendar.py runs the plans (`presetPlans` in
   schedules.json; `presetOn`/`presetLast` in the state); alert kind "preset" with its own switch.
3. ✅ **More from Discord.** /players (who is online, per server) and /backup (the same rules as the page's Back up:
   one job per server), an alert when players join or leave (from the player history), and its own on/off switch
   on the Discord bot page for every alert kind (the new join/leave and preset calendar alerts too). New alerts
   start off.
   _Done:_ discordcommands.py cmd_players / cmd_backup (free_server and run_job shared with /save);
   scheduler/playeralerts.py (Discord only, no event); alerts.ALERT_SWITCHES maps each kind to its switch.
4. ✅ **Clone server.** "Clone this server" opens the New server wizard filled in from the server (settings, mods,
   launch options) with new ports and passwords, a new name, and either an empty world or a copy of the current
   world (from its latest save; the source's files are only read). Nothing starts unless asked.
   _Done:_ "Clone this server…" on the Backups page; new-server.js cloneForm/cloneServer (copyFrom for settings and
   launch options, the mods and map, new admin password, a new join password when the source has one, fresh
   ports); the World row offers Empty world / Copy of X's world (server:<id>, the existing world import) / Another
   world. newserver defaults gain hasJoinPassword.

## Features 2 (done)

**All nine are done (2026-12-21).**

Nine features picked by the maintainer (2026-12-20): the presets switch first, then the rest from easiest to
hardest, **in this order**, one at a time. Each: its own commit(s), tests, all checks pass, a CHANGELOG note, and
marked ✅ here with a short "_Done:_" note.

0. ✅ **One-click rate presets.** Switch the open server to a saved preset (such as "Breeding weekend") in one go
   from the header: one confirm dialog lists the changes, then the files are saved with the usual backup,
   changed-on-disk check and -newsaveformat guard. The settings it replaced are remembered, so "Switch back"
   restores them the same way. The page shows which preset is active (until its settings are edited by hand) and
   says the new rates take effect at the next restart, with an optional "and restart now" (the normal safe
   restart job). Presets stay limited as they are (no passwords, ports or server.env).
   _Done: header button "Presets" (`editor/js/preset-switch.js`) opens a dialog: the presets, then the changes and
   Switch / Switch and restart now / Back. The switch saves through the normal `PUT servers/{id}/files`; a refused
   or cancelled save puts the editor back as it was. The manager keeps the switch per server
   (`PUT servers/{id}/active-preset`, `POST .../clear`, `presets-active.json`); a second switch keeps the settings
   from before the first, so Switch back returns to them. Refused while there are unsaved changes._
1. ✅ **Preset files.** Export a saved preset as a .json file and import one from a file (checked the same way as
   saving one; excluded keys dropped again; a name clash asks before replacing).
   _Done: `editor/js/preset-files.js` (file kind `supply-crate-preset`, version 1; name, source, saved, settings).
   Import sends the preset through the normal `PUT presets`, so the manager's checks and exclusions apply; the
   page says how many settings were left out. Download helper `downloadText()` (components.js) is shared with
   the files download._
2. ✅ **Your own console buttons.** On Players & console, save often used RCON commands as one-click buttons next to
   the fixed ones (add, rename, remove; kept on the manager). Commands that change things still ask first;
   shutdown commands stay blocked.
   _Done: `supply_crate/web/console_buttons.py` (one list for all servers in console-buttons.json, at most 40;
   BLOCKED_COMMANDS refused when saving), `GET/PUT /api/console-buttons`, `editor/js/console-buttons.js` (runs
   through the console's own `runConsoleCommand`, so the risky-command question applies). JSON file helpers moved
   from schedules.py to `supply_crate/jsonfiles.py`._
3. ✅ **Timed in-game messages.** Per server, messages broadcast over RCON on a repeating interval, plus a Message of
   the Day applied with SetMessageOfTheDay. Only while the server runs and RCON answers.
   _Done: schedule settings `messages` (on, every 5-240 min, up to 20 lines; old settings read as off);
   `scheduler/messages.py` TimedMessages (ServerChat through the new `Host.rcon`; waits while a job runs, retries
   when RCON doesn't answer, restarts the interval after a stop). The Message of the day stays the game's own
   setting ([MessageOfTheDay] in GameUserSettings.ini, read at every start); `POST servers/{id}/motd` sends the
   saved one with SetMessageOfTheDay. Section "In-game messages" on the Schedules page (`editor/js/timed-messages.js`)._
4. ✅ **Backup clean-up.** Show how much space undo points and backups use, and an opt-in setting (off by default) to
   keep only the newest N undo points. Never the newest undo point, never anything that isn't an undo point; every
   deletion logged.
   _Done: Space used table on the Backups page (from the backups list). Schedule setting `cleanup` (on, keep
   1-50; old settings read as off); `scheduler/cleanup.py` UndoCleanup calls `backups.clean_up_undo_points`
   (keeps at least the newest; goes through `delete_undo_points`, so only real undo-point folders; links left
   alone) when `undo_point_count` is over the limit and no job runs. README "Good to know" says so._
5. ✅ **Whitelist and admin lists.** Edit the join whitelist and the admin list per server, with player names where
   known; backed up before writing.
   _Done: the hermsi image copies only the two INIs from config/ at start; it never touches these lists, and ARK
   reads them from the data folder (`ShooterGame/Binaries/Linux/PlayersJoinNoCheckList.txt`,
   `ShooterGame/Saved/AllowedCheaterSteamIDs.txt`) when it starts, so they are edited in place (not through
   config/). `supply_crate/web/player_lists.py`, `GET servers/{id}/player-lists`, `PUT .../player-lists/{whitelist|admins}`
   (Steam/Epic IDs only, backup via `back_up_and_write_paths` to config-backups/, 409 before the first start);
   backups.SETTINGS_FILES restores them. Page: `editor/js/player-lists.js` on Players & console (names from the
   players online; item 8 can add more)._
6. ✅ **Disk and memory watch.** Free disk space for the servers folder and each running server's memory use; a
   warning on the page and a Discord alert (its own switch) when free disk drops below a threshold.
   _Done: `supply_crate/resources.py` (disk_space, memory_info from /proc/meminfo, container_memory from
   `docker stats --no-stream`; the new-server check reads memory through it too). `GET /api/resources`
   (`web/handlers/resources.py`); `GET /api/servers` has `lowDisk` (null, or free/total/level) for the header's
   warning chip `#diskWarn`. Alert settings `lowDisk` (off by default) and `diskGb` (5-100, default 20);
   `scheduler/diskwatch.py` DiskWatch looks every 5 minutes, one event per drop (posted in Discord only with
   the switch on), again only after the drive was back above the level plus 1 GB. Page: "Disk and memory" on
   the Backups page (`editor/js/disk-memory.js`); switch and level on the Discord bot page._
7. ✅ **All-server actions.** Save all, Back up all and Restart all (staggered), through the normal per-server jobs:
   busy servers are skipped and each result is reported.
   _Done: `supply_crate/web/all_servers.py` AllServers (on App): one action at a time (409 while one runs), each
   server in turn through `Jobs.launch` with the same commands as the buttons (moved to `web/actions.py`);
   skipped when its job runs, when stopped (save, restart) or when the command is refused (a save made a moment
   ago); waits for each job; restarts 3 minutes apart. `GET /api/all-servers`, `POST /api/all-servers/{action}`.
   Page "All servers" in the Servers menu (`editor/js/all-servers.js`), refreshed every 3 s while a run goes on._
8. ✅ **Player history.** Joins and leaves from the player polling; last seen and total playtime per player and a
   peak-players chart per server; the stored history is bounded.
   _Done: `supply_crate/web/player_history.py` PlayerHistory (player-history.json; per server: online now,
   players seen, joins and leaves, hourly peaks; limits MAX_PLAYERS 1000, MAX_EVENTS 200, PEAK_DAYS 30;
   playtime only between looks at most 10 minutes apart). Every fresh look in `Players.get` is recorded
   (`on_look`); `scheduler/playerpoll.py` PlayerPoll looks once a minute at running servers and once after a
   stop. `GET servers/{id}/player-history`; the player-lists answer gains `names`. Page: "Player history" on
   Players & console (`editor/js/player-history.js`, SVG chart of daily peaks for 14 days)._

## Features (done)

**All seven are done (2026-12-06).**

Seven features from the phases below, worked through **in this order**, one at a time. Each: its own commit(s),
tests, all checks pass, checked on a real server, a CHANGELOG note, and marked ✅ here with a short "_Done:_" note.

1. ✅ **Crash alerts with the log.** A crash alert (page and Discord) includes the last lines of the server log
   before the crash.
   _Done: `schedules.log_tail()` reads the last 12 lines (64 KB from the end; control characters dropped, each
   line at most 200 characters, 1,200 in all) of the crashed run's rotated log, or the current log for a crash
   loop without one. Events keep them as `log`; the Schedules page folds them under the event; Discord gets them
   as a code block._
2. ✅ **`/save` and `/restart` in Discord.** Same rules as the page's buttons: one action per server at a time, so a
   `/stop` or `/restart` that comes during a save waits for it (or is refused) and never cuts it short; `/restart`
   saves and waits for the save to finish before stopping; a second `/save` right after one is refused.
   _Done: both go through the manager's jobs like the buttons. `/save` runs the save job (`rcon --save-and-wait`:
   done only once the `.ark` file is newer and has not changed for 15 s) and edits its answer when the save is
   written; `/restart` asks to confirm, runs the safe stop then the start, and posts when the server is up. While
   any job runs, the manager refuses stop, force stop, restart, save and backups for that server (409), and the
   bot says "busy (saving)"; a second save within a minute gets 429. The console refuses `SaveWorld` (use the Save
   button), so every save is a job. Tested with a fake server whose save takes seconds to write._
3. ✅ **Presets and copying settings.** Copy settings from one server to another, and save a set of settings as a
   preset to apply later (never passwords, ports or session names).
   _Done: a Presets page (Server menu). "Copy from another server" and each saved preset first list every setting
   that would change (now / after, all ticked; tick all / untick all); applying changes the open files in the
   editor only, and Save writes them as usual (backup, changed-on-disk check). A preset is the settings of the
   pages' sections in GameUserSettings.ini and Game.ini, list keys (crafting costs ...) with all their lines.
   Never copied: any key naming a password, SessionName, Port, QueryPort, RCONPort, RCONEnabled, MultiHome,
   ActiveMods, ClusterDirOverride, the [SessionSettings] section, and server.env. Presets are kept in
   presets.json in the manager's settings folder (`supply_crate/presets.py`, which drops excluded settings
   again); `GET/PUT /api/presets`, `POST /api/presets/delete`._
4. ✅ **Changes before saving.** See exactly what will change in each file before it is written.
   _Done: Save (and Ctrl+S) first opens "Changes to save" (`editor/js/review.js`): each changed file with the
   lines taken out (red) and put in (green), three lines around each change, line numbers; Save writes, "Back to
   editing" writes nothing. Works with the manager and with files from this PC. Password values are hidden in it.
   The comparison is a longest-common-subsequence line diff after the common start and end; a part of more than
   4 million cells (lines × lines) shows as all removed, then all added._
5. ✅ **Cluster wizard.** Link servers into a cluster (shared cluster ID and folder) so players can move characters
   and items between maps.
   _Done: a Clusters page (Servers menu, `supply_crate/clusters.py`). The server image does the rest once
   `CLUSTER_ID` is set: its arkmanager config adds `-clusterid`, `-ClusterDirOverride=/cluster` and
   `-NoTransferFromFiltering`. Joining writes `CLUSTER_ID` in server.env, a `../clusters/<id>:/cluster` volume in
   compose.yaml and the six PreventUpload/PreventDownload settings in GameUserSettings.ini; leaving takes the
   first two out. The page shows every file change first (the Save dialog), the old files go to
   config-backups/<time>-cluster/, a file changed since the plan is refused (409), and so is a change while one
   of the servers has a job running. Nothing is started or stopped; the cluster folder is never deleted.
   Warns when the servers' mods differ or a server moves from another cluster. The Launch line page shows the
   cluster options for the next start. `GET /api/clusters`, `POST /api/clusters/plan|apply`._
6. ✅ **Mod items in the editors.** Crafting costs, stack sizes, loot crates and engrams also know items from the
   server's mods, when their files read like the game's.
   _Done: `gamedata.py` also reads the Workshop mods in the server's GAME_MOD_IDS (after the game's own files, so a
   game class wins over a mod's class of the same name). Mods made with the ARK dev kit are file version 403 or
   404 with 32-bit export sizes and offsets; the game's are 405 with 64-bit ones. Items are labelled with the mod's
   name from its mod.info; the status line names the mods read and those not downloaded yet. The scan runs again
   by itself when the mod list changes or a mod appears (CACHE_VERSION 9)._
7. ✅ **The manager in Docker.** An optional image and compose file to run the manager itself in a container.
   _Done: docker/Dockerfile (python slim with bash, docker-cli and docker-compose from Debian), docker/compose.yaml
   and docker/manager.sh (up, down, restart, logs, status, update), docs/docker.md, decision 0004. Host network
   and host PID, runs as the user with the docker group, the folder holding the servers and Archive/ at the same
   path, the terminal manager's settings folder, the PC's /etc/localtime. manager.sh refuses to start while
   something answers on the port, so two managers never run. Running `python3 ark-manager.py` is unchanged._

## Code quality plan 3 (done)

**All seven items are done (2026-12-16), released in 0.3.0.** Nothing is being worked on now: the next
work is whatever the maintainer picks.

Picked by the maintainer on 2026-12-16 after plan 2 and the "cleaner JavaScript" list were finished, worked
through **in this order**. Same rules as plan 2: no change in behaviour, all tests and checks pass, each item on
its own branch with its own pull request, marked ✅ here with a short "_Done:_" note.

1. ✅ **The App depends on small interfaces.** `web/app.py` takes the scheduler, the Discord bot runner and the
   game-data scanner as protocols from `interfaces.py`, not as the concrete classes (dependency inversion).
   _Done: `GameDataSource`, `BotControl` and `ScheduleControl` hold only what the App and the handlers use; mypy
   checks that `gamedata.Scanner`, `discordbot.Runner` and `schedules.Scheduler` fit them, and the fakes in
   `tests/test_app.py` are passed in without casts._
2. ✅ **Drop Python 3.10** (end of life October 2026): 3.11 is the oldest supported version.
   _Done: requires-python, ruff's target and mypy's version are 3.11, and GitHub tests 3.11 and 3.14. The
   TypedDicts that needed a `total=False` subclass for their optional keys are one class with `NotRequired`, and
   ruff's 3.11 upgrades were applied (`datetime.UTC`)._
3. ✅ **Split the Discord bot:** the gateway connection apart from the slash commands, with a command registry so a
   new command is added in one place.
   _Done: `discordbot.py` (1,262 lines) is now four modules: `discordapi.py` (REST, WebSocket, Discord's codes),
   `discordgateway.py` (`Gateway`: log in, heartbeats, reconnect and resume; `StatusBoard`; `BotAccount`),
   `discordcommands.py` (`SlashCommands`, `Replies`, `JobWatcher`, the manager client) and `discordbot.py`
   (settings, `Bot` joining the parts, `Runner`, the command line). A command is one method with
   `@slash_command(name, description, options...)`; the definitions sent to Discord are identical to before.
   tests/test_discord.py passes unchanged in what it checks; tests/test_discordcommands.py tests the registry._
4. ✅ **Split the scheduler:** settings, alerts, daily restarts, update checks, the crash guard and job following in
   their own classes, with `Scheduler` coordinating them. Checked old against new side by side.
   _Done: the `Scheduler` class (667 lines in `schedules.py`) is now the package `supply_crate/scheduler/`:
   `ScheduleStore`, `Alerter`, `RestartLauncher`, `DailyRestarts`, `UpdateChecker`, `CrashGuard`, `JobFollower`
   and `SchedulerHost`, with `Scheduler` (`core.py`) building them, ticking them in the old order and keeping the
   methods the page and the manager use. `schedules.py` keeps the rules, data shapes and the restart job. Checked
   by running the old and new scheduler through 80 random scenarios of 400 steps each (server states, players,
   jobs ending, crash logs, Docker restarts, mod and game updates, settings, cancels, manual actions), comparing
   the state, events, Discord posts, jobs started and the page's overview after every step: identical._
5. ✅ **Smaller JavaScript snapshot files:** targeted assertions where a whole-view snapshot adds little, keeping
   coverage and mutation scores at or above their floors.
   _Done: rather than drop views (each one kills mutants), a view is now saved as its line differences from the
   opening page or one of the test's last 8 views whenever that is shorter, or as "unchanged" when it is the same
   as one of them (`tests/js/view-diff.mjs`, with its own tests). dom-snapshots keeps every page whole, the
   opening page included. The 22 files went from 7.4 MB to 1.65 MB (largest 491 KB: dom-snapshots, every page
   once; the rest at most 239 KB). All 863 views rebuild exactly from the new files, so every change that was
   noticed before still is; JS coverage is unchanged._
6. ✅ **Automatic dependency updates** (Dependabot) for the GitHub actions, npm and pip, weekly and grouped.
   _Done: `.github/dependabot.yml`: every Monday, the actions (one grouped pull request, SHA pins and their
   version comments), npm and pip (minor and patch grouped per ecosystem, majors on their own, at most 5 open
   each) and the manager image's base (docker/Dockerfile). pip-audit's version in audit.yml stays pinned by
   hand (Dependabot doesn't read a `pip install` line)._
7. ✅ **Python handler tests in-process,** so mutation testing reaches the handlers; then the Python mutation score
   floor goes up and GitHub enforces it.
   _Done: the tests run the manager's App and request handlers on a thread in the test process
   (`tests/support.py`: `InProcessManager`) and call the command-line tools' `main()` directly (`run_main`);
   only the Discord and schedules tests still start the whole manager. New request tests for backups, schedules,
   game data, the launch line and the terminal. Coverage 88% -> 90% (floor 89); mutants reached by no test
   5,469 -> 2,503; mutation score 51.1% -> 61.1% (minimum 60). Every module has a floor in
   `scripts/mutation-floors.txt` (`scripts/mutation_scores.py`), checked on every run, GitHub's included. GitHub's
   run of every module is weekly, split over 4 machines (`--group K/4`, joined with `--combine`)._

## Code quality plan 2 (done)

**All 25 steps are done (2026-12-06).**

Goal: code that anyone reading the repo would call clean and professional: the usual best practices for Python,
JavaScript, HTML, CSS and Bash, and the SOLID principles. Same rules as plan 1: **no change in behaviour**, one step
(or one small group) at a time, all tests and checks pass, page checked by rendering every page with the old and
new build, checked on a real server, its own commit(s), and the step marked ✅ here with a short "_Done:_" note.
Every tool below is free and open source and is for development only: running Supply Crate still needs nothing but
Python's standard library, Bash and Docker.

Measured at the start (2026-12-06): `manager.py` 1,672 lines; 12 Python functions over 60 lines, 8 above complexity
15; 2 module-level globals set at run time (`SCHED`, `BOT`) plus the shared `JOBS` table; mypy `--strict` 9 errors
away; no test coverage report. The page: 21 scripts sharing about 280 global functions and 10 global state objects;
HTML built as text with about 260 hand-written `escapeHtml` calls; 142 inline `style="…"`; 115 buttons without a
`type`; no `<label for>` or ARIA; 48 `confirm()`/`alert()` pop-ups; 88 hard-coded colours in the CSS; the same
search box, picker and re-render code copied into five pages; adding a page means editing four files. No
JavaScript, CSS, HTML or shell linting. No CHANGELOG, SECURITY.md, `.editorconfig` or version tags.

### A. Tooling and repo basics (low risk, first)
1. ✅ **Repo files.** `CHANGELOG.md` ([Keep a Changelog](https://keepachangelog.com/)), `SECURITY.md` (how to report a
   problem privately), `.editorconfig`, a version number ([SemVer](https://semver.org/), starting at 0.1.0) with a
   git tag and release notes, GitHub issue and pull-request templates (in `.github/`, added by the maintainer).
   _Done: `CHANGELOG.md` (0.1.0 lists today's features), `SECURITY.md` (GitHub's private "Report a
   vulnerability"), `.editorconfig` (matches ruff and Prettier), issue forms (bug, idea; security goes to the
   private form) and a pull-request checklist; release steps in CONTRIBUTING; version 0.1.0 in `pyproject.toml`,
   tag `v0.1.0`._
2. ✅ **Stricter Python checks.** More ruff rule sets: `N` naming, `D` docstrings (Google style), `S` security
   (bandit), `PTH` pathlib, `PL` pylint, `C90` complexity, `RET`, `ARG`, `PERF`, `ERA` (commented-out code). mypy
   `--strict`. Fix what they find, or a per-line ignore with the reason. Complexity and length limits are
   switched on in step D4, once the long functions are split.
   _Done: all ten rule sets and mypy `strict` are on. Exceptions are named with a reason: per line, or in
   `pyproject.toml` for the complexity limits (until D4), commands run without a shell, and the tests (fixtures
   keep `os.path`, fake passwords and fixed values). Error classes end in `Error`, magic numbers are named
   constants, and the package uses `pathlib`._
3. ✅ **Test coverage.** [coverage.py](https://coverage.readthedocs.io/) in the tests workflow with a report and a
   minimum (today's figure, raised as steps add tests).
   _Done: coverage.py 7.18.0 in the tests workflow, also measuring the manager and commands that tests start as
   separate processes. The report goes on the run's summary page; the minimum is 82% (today: 82.2%; lowest are
   `rcon.py` 52% and `manager.py` 70%). How to run it is in CONTRIBUTING._
4. ✅ **JavaScript, CSS, HTML and shell checks.** [ESLint](https://eslint.org/) (recommended rules),
   [Stylelint](https://stylelint.io/) (standard config), [html-validate](https://html-validate.org/) for
   `editor/index.html`, [ShellCheck](https://www.shellcheck.net/) for `scripts/` and `templates/server/`; Prettier
   checked too. Versions pinned in `package.json` (development only), all run by the tests workflow. Fix what they
   find (shell: quoting, `set -euo pipefail` everywhere, usage text).
   _Done: `package.json` pins the tools; `npm run lint` and ShellCheck run in the tests workflow. ESLint knows that
   the editor files share one scope. Fixed: empty `catch` blocks explain themselves, needless escapes and
   assignments, a hidden byte-order mark, duplicate and deprecated CSS, an inline style, buttons without a type.
   One Stylelint rule (`no-descending-specificity`) stays off with the reason. All scripts use strict mode and print
   their usage. Every page compared old vs new in a browser (layout and HTML the same); the scripts compared in 19
   fake Docker/RCON situations (the same, except the `server.env` fix in the changelog)._
5. ✅ **One command for all checks.** A `pre-commit` config (or `scripts/check.sh`) that runs every check from steps
   2–4 and the tests locally, the same as GitHub does.
   _Done: `scripts/check.sh` (`--fix` formats first); the tests workflow runs the same script, and the tests also
   on Python 3.10 and 3.14, after a quoted type alias broke the tests on Python 3.12._

### B. The page: safe, valid, accessible HTML and clean CSS
6. ✅ **Safe HTML by default.** A small `html` tagged-template helper that escapes every value automatically, with an
   explicit `raw()` for trusted pieces; all 60 places that set `innerHTML` use it, and the hand-written
   `escapeHtml` calls go. Unit tests for the helper.
   _Done: `editor/js/html.js` (`` html`...` ``, `raw()`, `joinHtml()`, `setHtml()`); ESLint forbids setting `innerHTML` /
   `outerHTML` or calling `insertAdjacentHTML` directly; `escapeHtml` is gone. Tests in `tests/js/` (`npm test`).
   Every page renders the same as before._
7. ✅ **Accessible pages ([WCAG 2.1 AA](https://www.w3.org/WAI/WCAG21/quickref/) basics).** Every input has a label
   (`<label for>` or `aria-label`), every button a `type`, icon-only buttons an `aria-label`; page landmarks
   (`<header>`, `<nav>`, `<main>`); visible keyboard focus; toasts announced (`role="status"`). Checked with
   [axe-core](https://github.com/dequelabs/axe-core) in a browser test.
   _Done: the browser test runs axe-core (WCAG 2.1 A and AA rules) on all 29 pages, through the manager and with
   files, and fails on anything it finds (it found 504 problems first). Every control has an accessible name, every
   button `type="button"`, icon buttons an `aria-label`; the menu entries are real links (reachable with Tab, the
   open page marked `aria-current`); a visible focus outline; the toast is a `role="status"` live region; values
   left at the game default are shown in the muted colour instead of faded (faded text was too low in contrast).
   Otherwise every page renders and behaves the same._
8. ✅ **One dialog instead of browser pop-ups.** A `<dialog>`-based confirm/notice helper (keyboard and screen-reader
   friendly, matches the page) replaces the 48 `confirm()` / `alert()` calls.
   _Done: `editor/js/dialog.js` (`askToConfirm`, `askForText`, `showTextToCopy`) on one modal `<dialog>` in
   `index.html`: Enter = OK, Escape = Cancel, one question at a time. It replaces all 48 calls (40 `confirm()`,
   8 `prompt()`; there were no `alert()`s), with the same wording; where the old text explained "OK = … /
   Cancel = …", the buttons now carry those words. ESLint refuses `alert`/`confirm`/`prompt` (`no-alert`). The
   browser test checks Escape, OK and Enter, and runs axe-core with the dialog open. Every page renders the same._
9. ✅ **CSS.** The 142 inline styles become named classes; colours, spacing and radii come from custom properties
   (CSS variables) only; no `!important`; one naming pattern for classes.
   _Done: the 129 inline styles left (some had gone in earlier steps) are classes: small layout helpers at the end
   of `style.css` (`mt-4`, `mb-8`, `grow`, `hstack`, `text-bad`, …) and a few named ones (`num-box`, `title-row`);
   `summary` gets its pointer from one rule. `:root` holds the palette (45 new colours named by role), the spacing
   scale `--space-N` and the radii `--radius-N`; the rest of the file uses only those. `[hidden]` no longer needs
   `!important` (`.logp[hidden]` covers the one class that sets display; the browser test checks every hidden
   element stays hidden). Class names are kebab-case. Stylelint refuses hex colours outside `:root`, raw sizes in
   margin/padding/gap/border-radius and `!important`; ESLint refuses `style=` in the pages' HTML. Screenshots of all
   52 page views are pixel-identical to before, and the page compare finds every box and colour the same._
10. ✅ **Security headers from the manager.** Content-Security-Policy (the built page's script allowed by its hash),
    `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors 'none'`; POST requests only accepted from the
    manager's own page (same-origin check). Tests for each.
    _Done: `supply_crate/web/security.py`. Every answer gets `X-Content-Type-Options: nosniff`,
    `Referrer-Policy: no-referrer` and a Content-Security-Policy (`HandlerBase.end_headers`): the page's allows its
    inline script and style by SHA-256 hash, pictures from the manager and https (Workshop previews), requests to
    the manager only, no `<base>`, forms or framing; every other answer allows nothing. POST and PUT are refused
    (403) when Origin names another site, or, without Origin, when `Sec-Fetch-Site` says cross-site or same-site;
    requests with neither header (programs such as curl) still need the password. `tests/test_security.py` tests
    the rules and the running manager; the browser test serves the page with the real policy and fails on anything
    it blocks. Checked on the real servers: all 29 pages, the log stream and the Workshop pictures, nothing blocked._

### C. The page's JavaScript: modules and SOLID
11. ✅ **Shared components (don't repeat yourself).** One search box that keeps focus while typing, one picker (items,
    engrams, creatures), one page re-render helper and one link helper, used by Crafting costs, Stack sizes,
    Engrams, Loot crates and Dino spawns.
    _Done: `editor/js/components.js`: `rerenderPage`, `goToPage` / `wirePageLinks`, `wireSearchBox`, `pickerHits`,
    `pickerHtml` / `pickerRowHtml`, the "Add an item" box (`addPickerHtml`, `wireAddPicker`) and
    `classNameFromText`; tests in `tests/js/components.test.mjs`. Every page and picker behaves as before._
12. ✅ **Page registry (open/closed).** Each page registers itself once (name, menu group, render, wire, needs game
    data); the menu, page switching, game-data refresh and links come from the registry. Adding a page = adding one
    file.
    _Done: `editor/js/pages.js` (`registerPage`, `renderNav`, `render`, `rerenderGameDataPage`); every page file ends
    with its `registerPage({...})`; the old page lists are gone. Tests in `tests/js/pages.test.mjs`. The menu, header
    buttons and every page behave as before._
13. ✅ **API layer.** One module for all requests to the manager (errors, time-outs and JSON handled in one place)
    instead of `fetch` calls spread through the pages.
    _Done: `editor/js/api.js`: `apiPath()` builds every URL (each part encoded), `apiGet` / `apiPost` / `apiPut` send
    JSON, `ApiError` carries the manager's message and code, and a request stops after 2 minutes (long work runs
    as a job, so this only happens if the manager hangs). Tests in `tests/js/api.test.mjs`; the page sends the same
    requests as before._
14. ✅ **ES modules.** `import`/`export` instead of shared globals: one module per page plus shared modules (api,
    html, dialog, ini files, ARK values, catalog, state). `build.py` still produces the single page, with no npm
    needed to run it.
    _Done: every file in `editor/js/` is an ES module that imports what it uses and exports what others use.
    `index.html` loads `startup.js`, the only module that runs code at load: it calls each module's `init...()`
    (page registration, fixed controls) in the old order. `build.py` follows the imports from `startup.js` and joins
    the modules into one `<script type="module">`, refusing missing files or exports, unused modules and clashing
    names (`tests/test_build.py`). ESLint checks the modules as modules; the JS tests load them with
    `tests/js/editor-source.mjs`. Every page compared old vs new: same HTML, layout and requests._
15. ✅ **State.** The ten page state objects and the shared `state`/`gameData` get clear owners: each page keeps its
    own state; shared data (open server, INI files, game data) lives in one store with a small, documented API.
    _Done: every page's state object is private to its module. Shared data has one owner each: `game-data.js`
    (the game data, with lookups such as `gameDataList`, `normalRecipe`, `dinoInfo`), `worlds.js` (worlds to
    import), and `state` in `state.js` (open server, INI files, page, settings search), documented field by field
    with who changes it. Pages hear about a newly opened server through the registry (`serverOpened`,
    `closesOnServer`) instead of other modules resetting their state; the job watch, the page to return to and
    the local folder handles moved to the modules that use them. Tests for the game data and worlds modules. Every
    page compared old vs new._
16. ✅ **Type-checked JavaScript.** JSDoc types and `// @ts-check`, checked by the TypeScript compiler
    (`tsc --noEmit`) in the tests workflow; the code stays plain JavaScript.
    _Done: `npm run typecheck` runs the TypeScript compiler (7.0, dev only) over `editor/js/` with `tsconfig.json`
    (`checkJs` covers every file, so no per-file `// @ts-check`); `scripts/check.sh` and GitHub run it. Every
    exported function has JSDoc `@param`/`@returns` types, and the shared shapes are typedefs next to their owner:
    `Setting` (the catalog), `ServerSummary`, `Job`, `CrashSigns`, `Page`, `GameData` and its entries, `World`,
    `UeNode`, `Html`. Elements are found with typed `$`/`$$` helpers (ESLint refuses a direct `querySelector`). On
    top of the default checks, `strictFunctionTypes`, `strictBindCallApply`, `noImplicitThis`, `noImplicitReturns`
    and `noFallthroughCasesInSwitch` are on; full `strict` (about 1,200 more annotations for `noImplicitAny` and
    `strictNullChecks`) is left for later. The checker found that clearing the server log and console, and opening
    the server log panel, had broken in B6 (fixed in its own commit). Every page compared old vs new._
17. ✅ **JavaScript tests.** Unit tests with Node's built-in test runner for the pure modules (INI files, ARK value
    parser, html helper, catalog, share/weight maths), and a browser test that opens every page and fails on any
    console error.
    _Done: `npm test` has 57 unit tests (was 27): new ones for the INI and server.env files, ARK's nested values
    (parse, write back unchanged, field helpers), the settings helpers in `state.js` (files, keeping the original
    text, defaults, formatting), the catalog in the built page (fields, unique keys, types, defaults inside the
    slider ranges) and the Dino spawns share maths (shares, remove and undo, a new creature at 5%, weight for a
    share). `npm run test:browser` (`tests/browser/`, puppeteer-core, no browser download) serves the built page
    with a fake manager (made-up servers and game data), clicks all 29 pages through the manager and the settings
    pages with uploaded files, opens the server log, and fails on any page or console error; it would have caught
    the B6 log bug. It finds Firefox or Chrome itself and is skipped without one; `scripts/check.sh` runs both, and
    GitHub runs the browser test in Chrome._

### D. Python: SOLID structure
18. ✅ **Split `manager.py` (single responsibility).** HTTP server and routing, request handlers grouped by area
    (servers, files, backups, mods, schedules, Discord, game data), the job runner, and server discovery each get
    their own module.
    _Done: `manager.py` only starts things (71 lines). `supply_crate/web/`: `base.py` (HTTP checks, JSON,
    routing, the page), `handlers/` (one module per area: servers, files, logs, players, backups, worlds, game
    data, mods, Discord, schedules; each with its routes), `jobs.py`, `discovery.py`, `players.py`,
    `logstream.py`, `host.py`; `context.py` holds the bot, scheduler and game data until D19. Same API,
    same answers._
19. ✅ **No module globals (dependency inversion).** One `App` object (settings, scheduler, bot, jobs) is made at start
    and handed to the handlers; tests build an `App` with fakes instead of patching module attributes.
    _Done: `web/app.py`: `App` (server folders, password, `Jobs`, `Players`, game data, bot, scheduler, new-server
    lock) and `ManagerServer`, which hands it to every request (`self.app`). `main()` makes the App; the
    scheduler's `Host` works on it; the scheduler keeps the container start times itself. `context.py` and the
    job, player, RCON and save-time globals are gone. `tests/test_app.py` runs the web server in the test's own
    process on Apps with a fake scheduler and bot. The remaining patched attributes are the Discord, Steam and
    `/proc` addresses of library modules: D20 replaces them with interfaces. Same API, same answers._
20. ✅ **Small interfaces.** `Protocol`s for Docker, RCON, the Discord API, Steam and the clock; the real classes and
    the test fakes both implement them; the scheduler and the bot depend only on the protocols.
    _Done: `supply_crate/interfaces.py` (`Clock`, `Docker`, `Rcon`, `DiscordApi`, `Steam`); real classes
    `SystemClock`, `schedules.DockerCli`, `rcon.RconConnector`, `discordbot.DiscordRest` (REST and Gateway),
    `workshop.SteamWorkshop`. The `Scheduler`, the `Bot` and the manager's player list take them as arguments
    (the real ones by default). The tests hand in fakes instead of patching `container_started`,
    `check_game_update`, `rest`, `server_mods` and the Discord and Steam addresses. Still patched: the `/proc`
    paths and limits of `newserver`, `launchline` and `gamedata`, for D24's settings object. Same behaviour._
21. ✅ **Short functions (D4).** The 12 functions over 60 lines and the 8 most complex ones become named steps; ruff's
    complexity (`C90`) and length (`PLR0912`, `PLR0915`) limits switched on so they stay short.
    _Done: every function in `supply_crate` that was over 60 lines or over ruff's limits is split into named
    steps (backups, the Discord gateway, the game-data reader and summary, the new-server wizard, the scheduler,
    world import, the launch line, the Workshop search and two handlers). Handlers refuse a wrong value with
    `BadRequestError` (answered with 400 as before). `C901`, `PLR0912` and `PLR0915` are on for the shipped code;
    `tests/test_function_length.py` fails on any function over 60 lines. Old and new code were run side by side on
    the real game files, servers and settings, and on generated inputs: same results._
22. ✅ **Typed data.** Dataclasses or `TypedDict`s for the data passed around inside the code (game-data records,
    schedules, backups, jobs) instead of `dict[str, Any]`; `Any` only at the JSON edges.
    _Done: `TypedDict`s for the launch line (`WorldInfo`, `Report`, ...), backups (`BackupItem`, `FormatCheck`,
    ...), jobs (`interfaces.Job`, `JobExtra`; `Jobs` keeps a dataclass per job), schedules (`ServerSchedule`,
    `Alerts`, `ServerState`, `CrashSignals`, `UpdateCheck`, ...), game data (the file records and the page's
    `Summary`), worlds (`WorldSource`, `ResolvedWorld`), the Workshop (`ModDetails`, `interfaces.ServerMods`,
    `SearchResult`), the new-server `Plan`, the bot's `BotConfig` and the player list. `dict[str, Any]` went from
    197 uses to 36, all at the JSON edges: page requests and answers, Discord and Steam replies, values read from
    game files and the scan cache. Same answers: old and new code compared on the real servers and game files._
23. ✅ **Errors and logging.** One small exception family mapped to HTTP answers (bad request 400, not found 404,
    conflict 409); Python's `logging` instead of `print` in the manager and the bot; no silent `except Exception`.
    _Done: `web/errors.py` (`HttpError` with `BadRequestError` 400, `NotFoundError` 404, `ConflictError` 409,
    `TooSoonError` 429, `ServerFaultError` 500, `UpstreamError` 502, `UnavailableError` 503; keyword arguments
    become extra JSON fields). Handlers raise them and the router answers; `JobBusyError` is a `ConflictError`.
    The manager, the scheduler and the bot log with `logging` (module loggers, set up by `setup_logging()`); the
    command-line tools still print. Every `except Exception` logs the traceback (or was narrowed); ruff's BLE, LOG,
    G and T20 rules keep it that way. Answers unchanged (live check, tests)._
24. ✅ **One settings object.** Paths, ports and environment variables read in one place into a typed settings
    object.
    _Done: `supply_crate/settings.py`: `Settings` (servers folder, settings folder, password, Steam and Discord
    addresses, the bot's, scheduler's and countdown's timings, /proc) from `load_settings()`, plus `DEFAULT_PORT`
    and `manager_url()`; its docstring lists every environment variable. The duplicated "servers folder" and
    "settings folder" rules and the module-level environment reads are gone; tests point `ARK_PROC` at a fake
    /proc instead of patching module attributes (`ARK_MEMINFO` is gone). `tests/test_settings.py` checks the
    defaults and that no other module reads the environment. Answers unchanged (live check, CLI compare)._

### E. Documentation
25. ✅ **Developer docs.** An architecture overview (modules and how a request flows, with a diagram), the HTTP API
    listed from the route table (`docs/api.md`), CONTRIBUTING updated for the new layout and checks, short
    decision records for the big choices (standard library only, nothing exposed to the internet, one-file page).
    _Done: `docs/architecture.md` (the parts, with a Mermaid diagram and table; a request's path as a sequence
    diagram; jobs, scheduler and bot, the page, errors and logs, tests); `docs/api.md` written by
    `scripts/api_docs.py` from the route table and each handler's one-line docstring (`--check` in check.sh,
    `tests/test_api_docs.py`); CONTRIBUTING: new layout, how to add a request, links; `docs/decisions/` 0001–0003;
    README and AGENTS link them._

Order: A first (the checks make the rest safer), then B6, C11–C13, D18–D20, C14–C17, B7–B10, D21–D24, E. Steps
that touch the same files may be done together.

## Code quality plan 1 (done)

The first clean-up, before the repo went public. Worked through **in this order**, one step at a time. Each step: no change in behaviour,
all tests pass, checked on a real server, its own commit(s). New features wait until this list is done unless the
maintainer asks for one.

1. ✅ **Formatter and linter.** Add `pyproject.toml` with [ruff](https://docs.astral.sh/ruff/) settings (format +
   lint, line length 120), run `ruff format` and fix `ruff check` findings, and run both in the GitHub tests
   workflow. ruff is a development tool only: running Supply Crate still needs nothing but Python's standard library.
   _Done: rules E, W, F, I, UP, B, SIM, C4, RUF; files opened with `with` or `pathlib`; long strings split;
   tests may import after setting `sys.path` and keep long fixture lines._
2. ✅ **Split the web page.** `editor/template.html` (about 2,300 lines of HTML, CSS and JavaScript in one file) becomes
   `editor/index.html`, `editor/style.css` and JavaScript files split by area (settings, crafting costs, stack sizes,
   schedules, backups, mods, Discord, shared helpers). Clear names instead of short ones (`stParse` →
   `parseStackOverride`), no dense one-line functions. `build.py` still produces the single built page.
   _Done: 18 files in `editor/js/` in the original load order, joined into one `<script>` by `build.py`;
   JavaScript and CSS formatted with Prettier (`.prettierrc.json`); 226 top-level names renamed with a
   scope-aware tool and checked to leave the program otherwise unchanged. Later (2026-12): the long HTML strings in
   the JavaScript are split into short `...` + `...` pieces at tag boundaries (checked to build exactly the same
   strings), and nested choices moved into named constants (checked by rendering every page with the old and new
   build and comparing the HTML)._
3. ✅ **Split the web server's routing.** Replace the long `do_GET` / `do_POST` if/else chains in `ark-manager.py`
   (about 1,200 lines) with a route table and small handler functions grouped by area.
   _Done: `ROUTES` (one line per request: method, path, handler) at the end of `ark-manager.py`; `dispatch()`
   looks up the server folder for per-server routes and answers 400 for a bad request body; handlers are grouped
   by area, longer ones split (backups, new server, Discord, saving files). Checked by sending 159 requests to the
   old and new versions and comparing every answer. Later (2026-12): the live log stream is a small `LogStream`
   class (one method per job) with its own test, and the handler only writes the events._
4. ✅ **Type hints and docstrings** on every public function and class, and a type checker in the tests workflow.
   _Done: every function in the modules, `ark-manager.py` and `editor/build.py` has type hints, and every public
   one a docstring; [mypy](https://mypy-lang.org/) checks them (settings in `pyproject.toml`, run by the tests
   workflow). JSON-shaped data is `dict[str, Any]`; game-file tables are `TypedDict`s; what the scheduler needs
   from the manager is the `SchedulerHost` protocol. Where mypy can't follow correct code there is a
   `# type: ignore[code]` with the reason (25 of them). Checked by comparing the code with hints and docstrings
   removed: identical apart from two unused `=None` defaults dropped and two values given a local name. The test
   scripts are not type-checked yet (step 6)._
5. ✅ **Package layout.** Move the modules into a `supply_crate/` package with `pyproject.toml`, runnable as
   `python3 -m supply_crate`. Keep `ark-manager.py` as a thin launcher so existing installs, the systemd service and
   server `start.sh` scripts keep working.
   _Done: the nine modules are in `supply_crate/`, the web server is `supply_crate/manager.py`; they import each
   other with relative imports (no more `sys.path.insert` / `# noqa: E402`). `ark-manager.py` only runs the package.
   The command-line tools are `python3 -m supply_crate.<tool>`; the manager's jobs, `scripts/` and the new-server
   README use that form (PYTHONPATH points at the repo). `pyproject.toml` has `[project]` metadata (no
   dependencies, no install step). Checked by sending the same requests and jobs (backup, restore, save, import,
   remove) to the old and new versions: same answers apart from times and generated passwords. Server folders
   made earlier still have the old `rcon.py` path in their README._
6. ✅ **Standard test runner.** Turn the PASS/FAIL scripts in `tests/` into pytest (or unittest) tests, keeping the
   fakes for Docker, RCON, Discord and Steam, and run them with one command locally and on GitHub. Add `tests/` to
   mypy's `files` in `pyproject.toml` (checked, but test helpers need no annotations).
   _Done: `python3 -m unittest` runs everything (standard library, nothing to install; `python3 -m pytest` runs the
   same tests). Each script became test classes; setup moved into `setUpModule` / `setUpClass`, and steps that build
   on each other run in order by name (`test_1_…`, `test_2_…`). Every old PASS/FAIL line is a named sub-test
   (`CheckCase.check` in `tests/support.py`), so a failure names the check and the rest still run: the same 508
   checks as before, all passing, under both runners. All modules share one process now, so each one puts back the
   environment, working folder and patched attributes it changed (`Sandbox`), and `tests/__init__.py` points
   `ARK_MANAGER_CONFIG` at a throwaway folder so a test run never touches the real settings. mypy checks `tests/`
   (test functions need no annotations)._

Standards for all new or changed code, from now on: type hints and a docstring on public functions, descriptive
names, functions short enough to read on one screen, ruff-clean, and tests for every change.

## Principles
- **100% free.** No paid tools, services, tiers or licensing strings. Only code and data we write ourselves or that
  is clearly under a permissive license compatible with this project. When in doubt, build our own.
- **Never lose a world.** Safety rules below come before features.
- **Your files stay yours.** The manager edits your INI files in place and never regenerates them.
- **Few dependencies.** Python 3 standard library, Bash, Docker.

## Folder layout
```
<ArkServers>/                    any folder you choose, e.g. ~/ArkServers or /srv/ark
    ark-server-manager/          this repo: code only
    Servers/                     one folder per server (never committed)
        <Server-Name>/
            compose.yaml         container, map, ports
            server.env           session name, passwords, mods, launch options
            config/              GameUserSettings.ini + Game.ini (copied into the server at every start)
            start.sh, stop.sh    wrappers that call the repo's scripts/
            data/                game files, saves, backups, logs
    Archive/                     optional: old installs you're not ready to delete
```
- The manager finds servers in `<ArkServers>/Servers/*`, or directly in `<ArkServers>/*` if there is no `Servers`
  folder (a server folder needs `compose.yaml` + `config/`). Override with `--root` or `ARK_SERVERS_ROOT`.
- Per-server `start.sh`/`stop.sh` find the repo at `../ark-server-manager` or `../../ark-server-manager`
  (override with `ARK_MANAGER_DIR`) and call `scripts/start.sh|stop.sh <server-folder>`.
- Never in Git: `server.env`, `config/` INIs (they contain passwords), `data/`, `config-backups/`, logs.
  `.gitignore` guards these.
- Settings editor source: `editor/index.html` + `editor/style.css` + `editor/js/*.js` + `editor/catalog.txt` →
  `python3 editor/build.py` → `ark-settings-editor.html` (commit both).

## Feature map
| Feature | This project | Status |
|---|---|---|
| Server profiles | One folder per server; the app discovers them | ✅ |
| New server | Create a server from the manager (standalone folder that still runs with `./start.sh`), import a world, remove a server | ✅ |
| Remote control | Discord bot: `/status`, `/start`, `/stop` from anywhere, nothing exposed to the internet. Full access away from home: use a VPN to the PC (not part of Supply Crate) | ✅ |
| Install / update | Container image + arkmanager (`UPDATE_ON_START`) | ✅ |
| Settings editor | Named settings in categories, launch options, per-stat grid, list editor, custom settings, raw text | ✅ |
| Start / stop / restart | Safe stop with in-game countdown (see safety rules); force stop (no save) for a server stuck in a crash loop | ✅ |
| Manual world save | Save button, rate-limited | ✅ |
| Auto-save interval | `AutoSavePeriodMinutes` | ✅ |
| Launch options | `server.env` toggles; Launch line page: running / next-start command line, changes at restart, save-format check (editor and `start.sh` refuse to drop `-newsaveformat` from a world that needs it) | ✅ |
| Live server log | Server log panel | ✅ |
| RCON / players | Player list, kick/ban/unban, broadcast, RCON console, admin log | ✅ |
| Backups | Backups page: back up now, list (arkmanager backups, ARK's own copies, settings backups), download, restore with undo | ✅ |
| Scheduled restarts / updates | Schedules page: daily restart (time + days), restart when a game or mod update comes out, in-game countdown (skipped when nobody is on) or wait until everyone has left | ✅ |
| Crash-loop detection | Crash guard: game crashed twice in 20 min (since the container started), the world didn't load, or Docker keeps restarting it → automatic stop (no save if the world didn't load) + alert; warning + Force stop button | ✅ |
| Mods | `GAME_MOD_IDS` list with load order | ✅ |
| Mod details | Mods page: name, picture, size, last updated, "update available" from the Steam Workshop (no key needed) | ✅ |
| Mod search | Search the Workshop and add a mod from the Mods page (needs the user's own free Steam Web API key) | ✅ |
| Crafting costs | Crafting costs page: readable list, edit/add/remove, search, multiply many, duplicate check | ✅ |
| Stack sizes | Stack sizes page: overrides with normal size (game files), multiplier math, add/normal/remove, set or multiply many | ✅ |
| Engrams | Engrams page: level, points cost, hidden, no prerequisites, free at a level; normal level and cost from the game files; add/normal/remove | ✅ |
| Loot | Loot crates page: every crate's normal loot (game files); change it or add to it; edit sets, entries, items, chances, quantity, quality, blueprints; undo per crate | ✅ |
| Dino spawns | Dino spawns page: spawn more or less everywhere (by tag, optional area limit), replace or remove everywhere, and per spawn area: normal creatures with their share (game files), remove or add creatures | ✅ |
| Clusters | Shared cluster folder + `CLUSTER_ID` | planned |
| Discord | Bot with `/status`, `/start`, `/stop`; alerts (crashes, crash guard, restarts, updates) posted in a channel | ✅ |
| Discord announcements | Manual starts, stops and restarts (manager page or bot) posted in the alert channel, with who asked; a switch for each | ✅ |
| Multi-user | Not planned: one password for the manager (`--password`); the Discord bot has its own allow-list | — |

## Safety rules (non-negotiable)
1. **Never kill a server mid-save.** Stop = `SaveWorld` → wait until the save file has finished writing →
   switch off arkmanager's auto-restart → end the game process. Never `DoExit`: arkmanager treats it as a crash
   and restarts the server, and ARK's own exit save gets cut off after 20 s. `stop_grace_period: 5m`.
2. Edit `config/*.ini` (copied in at container start), never the live server INIs.
3. Line-preserving INI edits: comments, order, unknown keys and duplicate/list keys survive.
4. Back up INIs before every save; back up worlds before update or restore.
5. One scheduler only; one server action at a time; manual saves rate-limited.
6. No memory cap below ~12 GB per ASE server.
7. **Worlds saved with `-newsaveformat` only load with `-newsaveformat`.**
   When moving a server, compare the old log's `Commandline:` line with the new one; never drop launch flags.
   The manager reads the save version (first two bytes of `<Map>.ark`: 9 = classic, 11 = new format); the editor
   refuses to save and `start.sh` refuses to start when a new-format world would launch without the switch.

## Phases
1. ✅ Per-server folders, safe start/stop scripts, settings editor.
2. ✅ App shell: server list, start/stop/restart, status, manual save.
3. **Operations:** ✅ live log viewer. ✅ players + RCON console + broadcast. ✅ safe stop without a second save
   or auto-restart. ✅ backups page (back up now; list / download / restore = safe stop → prepare and check the
   backup → move current world aside as an undo point → put backup in place → start). ✅ launch-line view +
   `-newsaveformat` guard. ✅ force stop (no save) for a crash-looping server that can't answer RCON, with a
   crash-loop warning. ✅ Restore checks the backup's save format against the launch line first; on a mismatch it
   warns and offers to restore with -newsaveformat added or removed to fit the world (as importing does).
   ✅ Undo points can be deleted (per row, or "Delete older undo points…" keeping the newest), with a confirmation;
   only saves-set-aside/<time>/ folders, never while a restore/import runs; logged in HISTORY.txt and manager-admin.log.
4. **New servers from the manager**
   - ✅ Wizard (`newserver.py`, also a CLI): name, map (official and mod maps; the map mod goes first in the mod
     list), ports picked automatically (game, game+1, query, RCON; checked against every other server folder and
     against ports in use on the PC), admin password generated, optional join password, mods (IDs or Workshop
     links), starting settings (game defaults, or copied from another server: INIs, max players, launch options,
     Docker settings; never passwords, ports or the world). Live validation while typing.
   - ✅ Writes exactly what a hand-made server has: `compose.yaml`, `server.env`, `config/*.ini`, `start.sh`,
     `stop.sh`, `README.md`, empty `data/`. Built in a hidden folder and renamed into place. Nothing manager-only:
     the folder keeps working with `./start.sh` / `./stop.sh` even if the manager is never run again.
   - ✅ Optional first start (opens the server log), after a disk-space (30 GB) and free-memory (12 GB) check.
   - Later in the wizard: max players / PvE-PvP / launch options as questions (today: edit them afterwards).
   - ✅ Import a world (`worlds.py`, also a CLI): from another server's current world, any server's backup, or an
     old install under `Archive/` (found automatically: any `Saved/SavedArks/<Map>.ark` from an older install; their `SessionName` and `ActiveMods` are read for the label and mod list). Same map only.
     World, players, tribes and mod data (SaveGames) are copied (the source is never changed); the current world is
     moved to `saves-set-aside/` first, like a restore, so it can be undone. `-newsaveformat` is added or removed to
     match the world's save format (`server.env` backed up first). Optionally takes the world's mod list; otherwise
     mods the world used but the server doesn't load are pointed out. In the wizard ("World: Import a world…") the
     map and mods are set from the world and the import runs before the first start; on the Backups page the
     server is stopped (with warning) first and can be started again after.
   - ✅ Remove a server: type its name to confirm; safe stop (with warning) → the stopped container is removed →
     the folder is moved to `Archive/<folder>-removed-<time>/` with a `REMOVED.txt` saying how to bring it back.
     Never deletes anything; refuses if the server is still running or Archive/ is on another drive.
5. **Discord bot** (start / stop / status from anywhere, without opening the manager to the internet)
   - ✅ Discord bot (`discordbot.py`, standard library only: nothing to install; runs inside the manager). It
     connects out to Discord, so no port is opened and the manager stays private. Slash commands: `/status`
     (servers, players, free memory), `/start <server> [force]` (refuses below 12 GB free memory unless forced;
     posts when the server answers RCON, or why it failed), `/stop <server> [minutes]` (confirm button, then the
     same safe stop as the Stop button; posts when done). Server names autocomplete. Who may use it is a choice:
     "Only people I list" (Discord user IDs and/or role IDs; nobody if both are empty) or "Let Discord decide" (no
     ID check: the Discord server's channel access and Server Settings → Integrations command permissions decide).
     Either way it can be locked to one channel, and direct messages are refused. Set up on the
     "Discord bot" page: step-by-step guide, token (checked with Discord, never shown again), invite link, on/off,
     status and recent activity. Settings in `~/.config/ark-server-manager/discord.json` (0600), never in the repo.
     Gateway with heartbeat, resume and backoff; a refused token stops the bot with a clear message.
   - Later, if wanted: restart / save commands, crash alerts posted to Discord (with schedules).
   - ✅ Manual starts, stops and restarts (manager page or the bot's /start and /stop) are announced in the alert
     channel when they finish, with who asked ("by Sam in Discord" / "from the manager"). Switches: Starts, Stops,
     Restarts (Discord bot page, next to the other alert switches).
   - Not planned: web access from outside the home network. The manager controls Docker (root-equivalent on the
     PC), so it stays on the home network. For full access away from home, connect to the home network with a VPN
     (e.g. WireGuard) and open the manager as usual.
6. **Mods from the Steam Workshop**
   - ✅ Mods page per server (`workshop.py`, also a CLI): the mods in `GAME_MOD_IDS` in load order with name,
     picture, size and last update from Steam's public `GetPublishedFileDetails` (no key needed; batches of 100;
     cached for an hour in `~/.config/ark-server-manager/workshop-cache.json`, shown from the cache with a note
     when Steam can't be reached). Status per mod: up to date / update available (Workshop update time newer than
     the `__modversion__.info` arkmanager wrote when installing; restart to install) / not downloaded yet / not on
     the Workshop / not an ARK: Survival Evolved mod. Reorder, remove (with a warning), add by pasting Workshop
     links or IDs (checked first); "installed but not in the list" with one-click add. Edits go through the normal
     Save. Administration shows a summary with a "Manage mods…" button; the nav shows the number of updates; the
     new-server wizard shows mod names under its mod box.
   - ✅ Search the Workshop from the Mods page ("Search the Workshop…"): Steam's `IPublishedFileService/QueryFiles`
     (appid 346110) with the user's own free Steam Web API key, entered on the page with a step-by-step guide
     (steamcommunity.com/dev/apikey), checked with Steam before saving, kept in
     `~/.config/ark-server-manager/steam.json` (0600), never shown again or stored in the repo. Sort: best match,
     most subscribed, trending this week, recently updated, newest; "Show more" pages with Steam's cursor. Results
     show picture, name, subscribers, rating, size, last update, short description and tags, with "Add" (or
     "In the list"). Change / remove the key from the same panel.
7. ✅ **Schedules** (`schedules.py`, a thread in the manager, looks at every server every 30 s):
   - Daily restart at a set time and days (this PC's clock; still happens up to an hour late if the manager was
     busy or off, never later). Only while the server is running.
   - Restart when an update comes out: mod updates from the Workshop (as on the Mods page), game updates from
     `arkmanager checkupdate` inside the container; every 30 min to 4 h, never in the first 15 min after a start.
     Skipped when `UPDATE_ON_START` is off (a restart wouldn't install anything). If the same update still shows
     after restarting for it, it alerts once instead of restarting again.
   - The restart is a normal manager job (`schedules.py restart`): in-game countdown (warnings at 60/45/30/20/15/
     10/5/4/3/2/1 min) that skips ahead when nobody is online → `stop.sh 0` (save) → `start.sh` (updates first).
     Cancel works during the countdown (SIGTERM); once stopping begins it is ignored, so a save is never cut off.
   - If players are online: "Restart after the countdown" or "Wait until everyone has left" (at most 6 h, then the
     countdown).
   - Crash guard (on by default): crashes = rotated `ShooterGame-backup-*.log` files written after the container
     started (the manager's own restarts recreate the container, so they don't count). 2 in 20 min, a fresh
     `FailedAndRestored.bak`, or Docker restarting the container = crash loop, confirmed 50 s later, then stopped:
     force stop (no save) if the world didn't load, Docker is restarting it or RCON doesn't answer; otherwise a
     safe stop, and a force stop if that fails. Once per container start. Off = alert only.
   - Alerts: listed on the Schedules page (and in `<server>/manager-admin.log`); posted in Discord with the bot's
     token to an alert channel (default: the commands channel), per kind on/off, test message.
   - Settings `~/.config/ark-server-manager/schedules.json`, state `schedules-state.json` (0600).
   - Later: crash alerts that include the last lines of the server log; /restart and /save in Discord.
8. **Open-source release:** ✅ GPL-3.0 (LICENSE, notice in the README); ✅ README with requirements and install;
   ✅ nothing bundled from the game or wikis; ✅ tests run on GitHub on every push; ✅ history checked for
   personal data; publish on GitHub; later: screenshots, optional Docker image for the manager.
9. **Polish** (after the code-quality steps at the top): presets / copy settings between servers, cluster wizard, diff view before save, run the manager
   itself in Docker.

## Backlog — settings editor
- **A. Coverage** ✅ Common settings by name; anything else via **Add a custom setting**.
- **B. Crafting cost override helper** (`ConfigOverrideItemCraftingCosts`) ✅ "Crafting costs" page
  - ✅ B1 visual editor over existing lines (only changed lines are rewritten; unreadable lines kept as they are);
    duplicates flagged, exact copies removable in one click.
  - ✅ B2 resource dropdown from our own short list of common resources (class names only) + resources already in
    the file + "Other" for mod resources; items by class name or pasted blueprint path.
  - ✅ B3 normal recipes: `gamedata.py` reads each item's in-game name and BaseCraftingResourceRequirements from the
    server's own game files (Unreal packages, file version 405; ARK stores export size/offset as 64-bit). Base
    game + expansions; Mods and dev folders skipped; recipes inherited from parent classes; cached per file in
    ~/.config/ark-server-manager/gamedata/. Nothing from the game or the wiki is bundled (the wiki is CC BY-NC-SA
    and its robots.txt blocks api.php). Picker on "Add an item", "Normal recipe … Use the normal recipe" per item.
    Later: mod items (same reader on Content/Mods/<id>, if their packages read the same way).
  - ✅ B4 multiply the costs of the shown items.
  - Same pattern: ✅ stack sizes (Stack sizes page); ✅ engram overrides (Engrams page, reads EngramEntry*
    files); ✅ loot crates (Loot crates page, reads SupplyCrate* and LootItemSet* files); ✅ dino spawns (Dino spawns page, reads
    *_Character_BP* creature files, only their tables and class defaults, and *SpawnEntries* spawn areas).

## Other tools we looked at
arkmanager (powerful command line, no UI; we use it inside the container) and LinuxGSM (command line).
