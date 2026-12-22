# Changelog

All notable changes to Supply Crate are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and version numbers follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Until 1.0.0, a minor version (0.x.0) may change how
things work; the notes say so when it does.

## [Unreleased]

### Added

- Clone this server (Backups page): opens New server filled in from the server: its settings and launch options,
  mods and map, a new name, fresh ports, a new admin password (and a new join password if it has one). The world
  is an empty one, a copy of the server's world from its latest save (its files are only read), or another world.
  Nothing starts unless ticked. `GET /api/new-server` servers gain `hasJoinPassword`.
- Ban list on Players & console: everyone banned on the server, in game or from the manager, read from the game's
  own ban list (`data/server/ShooterGame/Binaries/Linux/BanList.txt`), with names where the player history knows
  them, and an Unban button for each (asks first; sent to the game with UnbanPlayer while the server runs, written
  to manager-admin.log). A ban from the players list shows up there at once. `GET /api/servers/{id}/player-lists`
  gains `bans`.
- Discord: `/players` lists who is online on each running server (or the one you name) and for how long, from
  the player history; `/backup` backs a server up now, the same as the Back up now button (a running server is saved
  first, one job per server), and says when the backup is written or why it failed. A new alert says who joined or
  left a running server (looked at once a minute; only posted in Discord, off by default). Every alert kind now has
  its own switch on the Discord bot page. `GET /api/servers/{id}/player-history` gains `since` for the players
  online.
- Preset calendar on the Schedules page: switch a server to a saved preset at set times and back again, every
  week (for example Friday 18:00 to Monday 06:00) or once between two dates. Each plan says when the settings
  apply: at the next restart, or by restarting at each switch (the scheduled restart, with the countdown and the
  players-online choice). The manager writes the settings files itself (backed up first, lines edited in place, only
  GameUserSettings.ini and Game.ini), so the page's Presets button shows the active preset. A switch waits while a
  job runs and is skipped when the server is already on a preset; the switch back is skipped, with an alert, when a
  setting the switch wrote was changed since or the switch was undone by hand. The coming switches are listed, and
  the Discord bot page has a switch for preset calendar alerts (off by default). `PUT /api/schedules/{id}` takes
  `presetPlans`; `GET /api/schedules` gains `presetSwitches` per server.
- Player history on Players & console: every player seen on the server, newest first, with when they were last
  seen and their total playtime; a chart of the most players online each day for the last 14 days; and the recent
  joins and leaves. The manager looks at who is online once a minute while a server runs (and once after it stops)
  and keeps the history in player-history.json, within limits (the newest 1,000 players and 200 joins and leaves
  per server, 30 days of hourly peaks). Time while the manager was off doesn't count as playtime. The join list
  and the admin list now show the names of every player seen on the server. New request
  `GET /api/servers/{id}/player-history`.
- All servers page (Servers menu): Save all, Back up all and Restart all. Each server's normal job runs, one
  server after another; a busy server is skipped, and so is a stopped one for a save or a restart. Restarts wait 3
  minutes after each server (with the players' warning you choose) so the servers don't all load at once. The page
  lists every server's result (done, skipped and why, or failed with the exit code). New requests
  `GET /api/all-servers` and `POST /api/all-servers/{save|backup|restart}`.
- Disk and memory: the Backups page has a "Disk and memory" section with the free space on the servers' drive,
  the PC's available memory and the memory each running server uses (from docker stats), with a warning when the
  drive is under the warning level or less than 12 GB of memory is left. The header shows "Low disk: … free" while
  the drive is under the level. The level (5 to 100 GB, 20 by default) and a low disk space Discord alert (its own
  switch, off by default) are on the Discord bot page; the manager looks every 5 minutes and alerts once each time
  the drive drops under the level. New request `GET /api/resources`; `GET /api/servers` gains `lowDisk`.
- Switch a server to a saved preset in one go: the header's new Presets button lists the presets; pick one, check
  the list of changes in the one dialog, and Switch saves the files straight away (backed up first, with the same
  changed-on-disk and save-format checks as Save). "Switch and restart now" also runs the normal safe restart. The
  button shows the preset that is active ("Preset: Breeding weekend") until one of its settings is changed, and
  "Switch back to the settings from before" restores what the switch replaced (kept on the manager in
  presets-active.json). Like presets, a switch never touches passwords, ports, the server name or server.env.
- Players & console: the join list (players who join without the server password, PlayersJoinNoCheckList.txt)
  and the admin list (AllowedCheaterSteamIDs.txt), with the names of players seen online. Add a player by ID or
  pick one who is online (making an admin asks first), remove one after asking. The manager writes the files where
  ARK reads them at start, after copying the old one to config-backups/ (restorable on the Backups page, which now
  also restores these two files); each save is written to manager-admin.log. Changes apply from the next start.
- Backups: a Space used table (how many backups, undo points, ARK's copies and settings backups there are, and
  the space each kind takes), and an undo-point clean-up, off unless you switch it on: it keeps the newest N undo
  points (1 to 20 on the page) and deletes older ones automatically. It never deletes the newest undo point or
  anything that isn't an undo point, waits while a job runs, and writes each deletion to manager-admin.log and
  saves-set-aside/HISTORY.txt.
- Schedules: in-game messages. Timed messages are sent to the game chat while the server runs, one each interval
  (5 minutes to 4 hours), in turn; the first comes one interval after a start, and none while a job (such as a
  restart's countdown) runs. "Show it in game now" sends the saved Message of the day (Administration) with
  SetMessageOfTheDay, so a new one shows without a restart. Each message sent is written to manager-admin.log.
- Players & console: your own console buttons next to the Quick ones. "Edit your buttons" adds a button (for the
  command typed in the console, or any other), renames or removes one. The buttons are kept on the manager
  (console-buttons.json) and shown for every server. A button runs its command as if typed: commands that change
  things still ask first, and shutdown commands and SaveWorld can't be made into buttons.
- Presets as files: Export on the Presets page downloads a preset as a .json file, and "Import a preset file…"
  adds one (from this or another Supply Crate). An imported preset is checked like one saved here: passwords,
  ports and the like are left out again (the message says how many), and a preset of the same name is only
  replaced after asking.

- Taming & Breeding: a "Keep in step with Baby mature speed" switch under the imprint interval. While it is on,
  the interval is written as 1 ÷ the mature speed (and follows it when the mature speed changes), so babies get the
  same number of imprints as in an unchanged game however fast they grow. Remembered per server in the browser.

### Changed

- Crafting costs: an item you add is listed at the top, open, with a "Just added" mark and the cursor in its
  first amount, instead of at the bottom of a long list. Items added since the server was opened stay at the top
  (newest first); the rest keep the file's order.
- A new look for the settings editor (looks only: every button, setting and page works as before). The header
  groups its buttons (the server and its status, the server's pages, starting and stopping) with small icons;
  Save is an outline until there is something to save; sliders fill in amber up to their value; text fields are
  darker with an amber ring while typing; notes start with an "i" (or "!" for a warning). The menu has an icon
  per page, counts as small pills and the open page in amber; each page has a title above it (its group, the open
  server and its name); section headings have an amber mark; settings sit in one rounded card, and a setting
  that differs from the game default has an amber edge and a "changed" mark instead of a gold background (the
  "default" tag is gone: it was most rows). "＋ New server" in the menu is "New server" with a plus icon.
  Pages and lists with nothing in them yet ("No backups yet.", "No settings match." and the like) show the
  message in a dashed frame under an icon, and the empty admin console says what shows there.
- On a phone (820 px wide or less) the editor has a one-row header (the server, its status and Save), the menu
  as a row of pages to swipe through (it was hidden, so settings pages couldn't be reached on a phone), and a bar
  at the bottom with Menu (every page, under its group), Players, Restart, Log and Save, which work exactly like
  the header's buttons. The header's separate "Discord bot" button for phones is gone: the menu row has it.
- Clusters, Crafting costs, Dino spawns, Engrams, Loot crates, New server, Stack sizes and Discord bot no longer
  repeat their name in a heading under the page title.
- The Python mutation floors and minimum now come from GitHub's own run, where they are enforced: a few modules
  score a little lower there than on a local run (60.4% in all, against 61.1%), so the minimum is 59%.

### Fixed

- Presets page: nothing could be typed in the preset name box (its Enter handler cancelled every other key). The
  same mistake blocked typing a player ID on Players & console (join list and admin list). A lint rule now refuses
  such handlers, and a test types in the text boxes of the pages that have them.

## [0.3.0] - 2026-12-17

Short descriptions for every setting, starting and stopping moved from Bash into Python, Python 3.11 or newer,
and a code base split into smaller parts with stronger tests (Python mutation score 49% to 61%).

### Changed

- Every setting in the settings editor now has a short description of what it does and, for numbers, which way
  is which (for example "Higher = dinos hit harder"). The descriptions are written for Supply Crate, not copied
  from the ARK wiki.
- Starting and stopping a server moved from Bash into Python (`supply_crate/control.py`), with tests for every
  safety rule. `./start.sh` and `./stop.sh` in a server folder work as before, with the same options, messages and
  exit codes. The manager's Start, Stop, Restart and Force stop buttons, scheduled restarts and the crash guard run
  the Python code directly; a restart is one job instead of two scripts chained.
- `start.sh` needs `python3` (it used to skip the launch line check without it).
- The manager no longer runs a server folder's own `start.sh` / `stop.sh` for Start, Stop and Restart, so changes
  made to those two files by hand only apply when they are run from a terminal.
- Every Python test now sets up its own state, so each one passes on its own and in any order;
  `python3 -m tests.shuffled` runs them in a random order, and the checks (`scripts/check.sh`, GitHub) do so.
- Mutation testing of the Python package with mutmut (`scripts/mutation-python.sh`; GitHub runs it on the modules a
  change touches and shows their score). The tests catch 49.3% of the 22,378 small changes it makes, and a run of
  every module fails below 49%.
- The web App and its request handlers know the scheduler, the Discord bot and the game-data scanner only through
  small interfaces (`supply_crate/interfaces.py`), so tests hand in fakes without casts.
- The Discord bot's code is split into its connection to Discord (`discordgateway.py`), its slash commands
  (`discordcommands.py`, where a command is declared once) and Discord's API (`discordapi.py`). The bot works
  as before.
- The scheduler is split into one part per job (settings, alerts, restarts, update checks, crash guard, following
  jobs) in `supply_crate/scheduler/`. It works as before.
- The page tests save each view as its differences from an earlier one when that is shorter: the saved views take
  1.65 MB instead of 7.4 MB, and a change to a page shows up once instead of in every view of it.
- Dependabot proposes updates to the development tools, the GitHub actions and the manager image's base every
  Monday, grouped to keep the pull requests few.
- The Python tests run the manager's request handlers and the command-line tools inside the test process, so
  coverage and mutation testing see them: mutation testing now catches 61.1% of the changes (was 51.1%), the
  minimum is 60%, and each module has its own floor (`scripts/mutation-floors.txt`) that GitHub checks on every
  run. The coverage minimum is 89%.
- GitHub tests every Python module once a week (Sundays) instead of every night, split over 4 machines that run
  side by side, so a full run takes about a quarter of the time.

### Removed

- Python 3.10 is no longer supported (it reached its end of life in October 2026): Supply Crate needs Python 3.11
  or newer.

## [0.2.0] - 2026-12-07

New pages (Presets, Clusters), Discord `/save` and `/restart`, Workshop mods in the game-data editors, the
manager in Docker, and a much more thoroughly checked code base.

### Added

- The manager can run in a Docker container: `docker/manager.sh up` starts it in the background and again after
  a reboot (see docs/docker.md). Running it in a terminal works as before, with the same settings. The script
  writes this PC's values to `docker/.env`, so plain `docker compose up -d` in `docker/` works too.
- Crash alerts include the last lines of the server log before the crash: under the event on the Schedules page
  and in the Discord alert.
- Discord `/save` and `/restart`. `/save` says when the save has been written; `/restart` asks to confirm, then
  warns players, saves, stops and starts the server and posts when it is up. Like the page's buttons, only one of
  save, stop, restart or backup runs at a time for a server, so a stop can never cut a save short.
- **Presets** page: copy settings from another server, or save a server's settings as a preset and apply it to any
  server later. Every change is listed first, and you pick which to apply; nothing is written until you click
  Save. Passwords, ports, the server name, mods, RCON and cluster settings and server.env are never copied.
- **Clusters** page: put servers in a cluster so players can take characters, items and dinos between maps, and
  choose what they may carry. It shows every file change first, backs up the old files and never starts or stops
  a server; the changes apply at each server's next start.
- The crafting costs, stack sizes, engrams and loot crates editors also know the items and engrams of the server's
  Workshop mods, labelled with the mod's name. The item list is read again by itself when the server's mods change
  or a mod has been downloaded.
- **Changes before saving**: Save first shows each file's changes line by line (taken out in red, put in in
  green) and writes only when you click Save there. Password values are hidden in it.

### Changed

- The page's JavaScript tests now also drive the whole page in jsdom (every page, button and field); they cover
  over 97% of its lines, and `npm test` fails if that drops. Every view those tests see is also compared with
  a saved copy, so a change to what any page shows is noticed.
- Mutation testing of the page's JavaScript with StrykerJS (`npm run test:mutation`; GitHub runs it on the
  modules a change touches): it shows which small changes to the code no test would notice. The tests now catch
  over 76% of them, and the run fails below 75%.
- The editor's JavaScript is type-checked in TypeScript's strict mode (no unchecked `null`, no implicit `any`).
  Nothing changes on the page.
- A repeated-code check (`scripts/find_duplicates.py`) runs with the other checks; the editor's repeated code
  (date format, exact-copy removal, class-name labels, two file classes, the monospace font) is now shared.
- The settings page's long functions are split into short named steps, and ESLint keeps them short (at most 60
  lines, complexity 10, 4 parameters, 4 levels deep), as the Python code already was. Nothing changes on the page.
- Optional git hooks (`scripts/install-hooks.sh`): quick checks before each commit, every check before each push.
  `scripts/check.sh --quick` runs the quick ones by hand.
- An empty `ARK_MANAGER_PASSWORD` means no password (as if it weren't set).
- A manager started while another one has its port stops at once with "Port … is already in use" instead of a
  traceback, before its schedules or Discord bot start.
- The RCON console refuses `SaveWorld`: use the Save button, which waits until the save has been written and
  keeps a stop or restart from starting meanwhile.
- The settings page builds all its HTML with a small helper that escapes every value, so text from a server or
  a file can never turn into markup.
- A request to the manager that gets no answer stops after 2 minutes with a message, instead of waiting forever.
- The settings page works better with the keyboard and screen readers: the menu can be reached with Tab, the
  control that has the keyboard shows an outline, every control has a name a screen reader can read out, and
  messages at the bottom of the page are announced. Settings left at the game default are shown in a muted colour
  instead of faded, which was hard to read.
- Questions such as "Discard unsaved changes?" or "Warn players how many minutes…" open in the page's own
  dialog instead of the browser's pop-up. Enter answers OK and Escape Cancel; where a choice has two outcomes, the
  buttons say what they do (for example "Start it" and "Leave it stopped").
- The manager's log lines (in the journal when it runs as a service) start with their level and the part that
  wrote them, for example `INFO supply_crate.schedules: ...`, and unexpected errors are logged with their full
  traceback instead of one line.

### Security

- The manager's answers carry security headers: the page may run only its own script and style
  (Content-Security-Policy), may not be shown inside another site, and answers are never guessed as another file
  type or tell other sites where you came from. A change request that a browser marks as coming from another site
  is refused even when it has no Origin header.

### Fixed

- The Presets page no longer asks the manager again and again when loading the presets fails; it shows why and
  offers Try again.
- `start.sh` no longer stops without a word when a server folder has no `server.env`: it says the file is missing
  (a server can't run without it).
- `start.sh` and `stop.sh` print their usage for `--help` or a missing server folder.
- `python3 -m supply_crate.worlds list` finds the servers folder the same way as the manager (`Servers/` next to
  the repo folder if there is one, else the folder around it).
- The server log panel shows the log again, and its Clear button and the console's Clear button work (they
  stopped working with the HTML helper above, before any release).
- Loot crates: a crate's normal loot shows each item's chance again (it showed `<span ...>` text instead), and an
  entry without items says "No items" (normal loot) or "No items yet" (your changes) again. Both broke with the
  HTML helper above, before any release.

## [0.1.0] - 2026-12-05

The first numbered release: everything Supply Crate does today.

### Added

- **Settings editor**: about 270 settings with readable names, grouped by topic and searchable; launch options,
  per-stat grid, list editor, custom settings and raw text. INI files are edited in place (comments, order and
  unknown lines kept) and backed up before every save.
- **Start, stop and restart**: in-game countdown, save, and wait until the save has finished; never cuts a save off.
  Force stop (no save) for a server stuck in a crash loop. Manual world save, rate-limited.
- **Launch line**: the running and next-start command line, and a save-format check (the editor and `start.sh`
  refuse to drop `-newsaveformat` from a world that needs it).
- **Players & RCON console**: player list, kick, ban and unban, broadcast, console, admin log; live server log.
- **Backups**: back up now; list, download and restore backups. The world a restore replaces is kept as an undo
  point; undo points can be deleted after a confirmation.
- **New server wizard**: name, map, ports picked automatically, passwords, mods and starting settings; writes a
  standalone server folder that also runs with `./start.sh`. **World import** from another server, a backup or an
  older server install, and **remove a server** (moved aside, never deleted).
- **Mods**: details and update status from the Steam Workshop, reorder, add and remove; Workshop search with your
  own Steam Web API key.
- **Schedules**: daily restarts and restarts for mod and game updates, with a countdown or waiting until everyone
  has left. A **crash guard** stops a server that keeps crashing.
- **Discord bot** (optional): `/status`, `/start` and `/stop`, and alerts for crashes, restarts, updates, starts and
  stops in one alert channel, each kind with its own switch.
- **Game-data editors** that read the game's own files: crafting costs, stack sizes, engrams, loot crates and dino
  spawns.
- Project files: GPL-3.0-or-later license, README, contributing guide, this changelog, a security policy,
  `.editorconfig`, and issue and pull-request templates.

[Unreleased]: https://github.com/Enkendu/supply-crate/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Enkendu/supply-crate/releases/tag/v0.3.0
[0.2.0]: https://github.com/Enkendu/supply-crate/releases/tag/v0.2.0
[0.1.0]: https://github.com/Enkendu/supply-crate/releases/tag/v0.1.0
