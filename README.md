# Supply Crate

*A server manager for ARK: Survival Evolved on Linux.*

A small, free, self-hosted web app for running **ARK: Survival Evolved** dedicated servers on Linux with Docker.
It covers much of what the Windows server tools do, as a web page you can open from any PC on your network.

- **Settings editor**: ~270 common settings with readable names, switches and sliders, organised like the Windows Ark Server Manager
  (Administration, Rules, Players, Dinos, Taming & Breeding, Structures…), plus launch options, mods,
  per-stat multipliers, list overrides (crafting costs, stack sizes, loot…), and a raw text view.
- **Crafting costs** page: every crafting cost override with a readable name and its cost ("1 Metal Ingot + 1
  Gunpowder"); edit resources and amounts, add items (mod items too; a pasted blueprint path works), remove them,
  search, multiply the costs of many items at once, and spot items listed twice (exact copies removed in one click).
  Lines you don't touch are kept exactly as they are. **Add an item** searches every craftable item of the base
  game and its expansions and adds it with its normal recipe; each item shows its normal recipe with a button to
  go back to it. Names and recipes are read from the server's own game files (nothing from the game is shipped
  with the manager); the first read takes about a minute and is cached.
- **Stack sizes** page: stack size overrides per item with readable names, the normal stack size (from the game
  files) and what it comes to in game with the server's Item stack size multiplier ("300 × 2 = 600") unless
  "Ignore the multiplier" is on. Add any item from the game's item list (or a mod item by class name), set it back
  to normal, remove, duplicate check, and set or multiply the stack size of many items at once.
  Saves straight to your INI files, keeping comments, order and anything it doesn't recognise. Every save is backed up.
- **Start / Stop / Restart** that never cuts off a save: in-game countdown, `SaveWorld`, wait until the save file has
  finished writing, then exit. Refuses to stop if the save doesn't finish.
- **Force stop** for a server stuck in a crash loop or that can't answer RCON: no warning and no save, Docker
  stops restarting it. The status chip warns "crash loop?" when the game crashed twice in 20 minutes or ARK
  couldn't load the world, and the button only shows up then.
- **Schedules**: a daily restart at a set time and days, and/or a restart when an update comes out (mod updates
  from the Steam Workshop, game updates asked from arkmanager in the container). Every restart has an in-game
  countdown that is skipped when nobody is online; or it waits until everyone has left (6 hours at most). The
  restart saves first and installs game and mod updates on the way up.
- **Crash guard**: a server that keeps crashing (the game crashed twice in 20 minutes, the world didn't load, or
  Docker keeps restarting it) is stopped automatically, without saving when the world didn't load. Restarts made
  with the manager don't count as crashes. Alerts for crashes, restarts and updates are listed on the Schedules
  page and, with the Discord bot set up, posted in a Discord channel.
- **Save world** button (rate-limited), **live server log** panel, server status.
- **Backups**: back up now, and list / download / restore arkmanager's backups, ARK's own world copies and your
  settings backups. A restore stops the server safely, moves the current world aside as an undo point (nothing is
  deleted), puts the backup in place and can start the server again. Before a world restore it checks the
  backup's save format: if it doesn't fit the launch options it warns and can add or remove `-newsaveformat` to match.
  Undo points stay until you delete them (one at a time, or all but the newest), after a confirmation.
- **Launch line**: the full command line the server is running with (read from the live process), the one the
  next start will use (built from `server.env` + `compose.yaml` the way the container does), what changes at the next
  restart, and a save-format check: a world saved with `-newsaveformat` only loads with `-newsaveformat`, so the
  editor won't save and `start.sh` won't start a server that would crash-loop on its own world.
- **Players & console**: who's online (refreshes every 15 s), message everyone in game, run any admin command
  over RCON and see the reply, kick and ban with a confirmation. Shutdown commands are blocked in the console
  (use Stop/Restart). Every admin action is recorded in `<server>/manager-admin.log`.
- **New server**: pick "+ New server…" in the server list. Name, map (official or a mod map), mods, generated
  passwords, ports picked automatically (checked against your other servers and against ports in use on the PC),
  game-default settings or a copy of another server's settings, and an optional first start after a disk and memory
  check. It writes a normal server folder (`compose.yaml`, `server.env`, `config/`, `start.sh`, `stop.sh`, README)
  that keeps working with `./start.sh` / `./stop.sh` without the manager. Command line: `python3 -m supply_crate.newserver`.
- **Import a world** from another server, any server's backup, or an old install in `Archive/` (e.g. a Windows
  Ark Server Manager or Palisade install), in the new-server wizard or on the Backups page. Players, tribes and mod
  data come along; the current world is kept as an undo point; `-newsaveformat` is set to match the world.
- **Remove a server**: safe stop, then the whole folder is moved to `Archive/`. Nothing is deleted.
- **Mods page**: each server's mods with name, picture, size and last update from the Steam Workshop (no key
  needed), "update available" / "not downloaded yet" per mod, add by pasting a Workshop link, reorder, remove.
  "Search the Workshop…" finds ARK mods by name and adds them with one click (needs your own free Steam Web API
  key; the page shows how to get one).
- **Discord bot** (optional): `/status`, `/start` and `/stop` from Discord, wherever you are. The bot connects out
  to Discord, so nothing on the PC is opened to the internet, and only the Discord users or roles you list can
  use it. Set it up on the manager's "Discord bot" page (step-by-step guide there). Nothing to install.
- Python 3 standard library only. No installs, no accounts, no paid tiers.

> Status: in active use on a few private servers. Expect rough edges; issues and ideas are welcome. Built with AI assistance
> ([details](#built-with-ai-assistance)).

## Requirements

- Linux with Docker and the Docker Compose plugin. Your user must be in the `docker` group (`docker ps` works
  without sudo).
- Python 3 (standard library only, nothing to `pip install`).
- About 12 GB of free memory per running ARK server, and disk space for the game (about 20 GB per server plus mods).

## Install

```bash
mkdir -p /srv/ArkServers && cd /srv/ArkServers     # or any folder you like, e.g. ~/ArkServers
git clone https://github.com/Enkendu/supply-crate.git ark-server-manager
python3 ark-server-manager/ark-manager.py           # then open http://localhost:8080
```

The examples below use `/srv/ArkServers`; use your own folder instead.

## How it fits together

```
/srv/ArkServers/
    ark-server-manager/                 <- this repo (code only)
        ark-manager.py                  starts the manager (same as python3 -m supply_crate)
        supply_crate/                   the Python code (standard library only)
            manager.py                  web server + API (start/stop/save/logs/files)
            rcon.py                     talks to a server over RCON (save, chat, ListPlayers…)
            backups.py                  list / create / restore world and settings backups (also a CLI)
            launchline.py               launch line view + save-format check (also a CLI)
            newserver.py, worlds.py     new servers, removing servers, importing worlds (also CLIs)
            schedules.py                schedules, update restarts, crash guard, alerts (runs in the manager)
            gamedata.py                 item names, normal recipes + stack sizes read from the game files (also a CLI)
            workshop.py, discordbot.py  Steam Workshop details and search; the optional Discord bot
        ark-settings-editor.html        the UI (built from editor/; also works opened directly in Chrome/Edge)
        scripts/start.sh, stop.sh       safe start/stop for any server folder
        editor/                         editor source: index.html, style.css, js/, catalog.txt;
                                        build with: python3 editor/build.py
        templates/server/               starting point for a new server folder
        ark-manager.service             systemd user service
    Servers/                            <- your servers (never committed)
        My-Server/
            compose.yaml                hermsi/ark-server container, ports, map
            server.env                  session name, passwords, mods, launch options
            config/GameUserSettings.ini your settings (copied into the server at every start)
            config/Game.ini
            start.sh, stop.sh           small wrappers that find ../../ark-server-manager/scripts
            data/                       game files, saves, backups, logs
    Archive/                            <- optional: old installs you're not ready to delete
```

The manager finds servers in `ArkServers/Servers/` (or directly in `ArkServers/` if there is no `Servers` folder).
Override with `--root` or `ARK_SERVERS_ROOT`.

Each server runs in its own container from the [hermsi/ark-server](https://hub.docker.com/r/hermsi/ark-server) image
(arkmanager inside). The manager never generates INI files; it edits yours in place.

## Quick start

```bash
# Run the manager (this PC only)
python3 /srv/ArkServers/ark-server-manager/ark-manager.py
# open http://localhost:8080
# (or, from the repo folder: python3 -m supply_crate)

# From other devices on your network (a password is required)
python3 ark-manager.py --lan --password 'pick-one'
```

Your user must be in the `docker` group (`docker ps` works without sudo) for Start/Stop and status.
To run it in the background at boot, see the comments at the top of `ark-manager.service`.

### Add a server
Easiest: "+ New server…" in the manager, or from a terminal in the repo folder:
```bash
python3 -m supply_crate.newserver ports                      # suggested free ports and what is taken
python3 -m supply_crate.newserver create --name "My Server" --map Ragnarok [--copy-from Other-Server] [--mods 731604991]
```
By hand:
```bash
cp -r templates/server /srv/ArkServers/Servers/My-Server
cd /srv/ArkServers/Servers/My-Server
cp server.env.example server.env      # then edit it
# edit compose.yaml: container_name, SERVER_MAP, ports
./start.sh
```

### Command line
In a server folder:
```bash
./stop.sh            # 5-minute warning, save, stop      ./stop.sh 0  (no warning)
./stop.sh --force    # crash loop / no RCON: NO save, stop at once (waits for a save already being written)
./start.sh
```
The tools in `supply_crate/` run as `python3 -m supply_crate.<tool>` from the repo folder (from anywhere else, put
`PYTHONPATH=/srv/ArkServers/ark-server-manager` in front):
```bash
cd /srv/ArkServers/ark-server-manager
python3 -m supply_crate.rcon /srv/ArkServers/Servers/My-Server ListPlayers
python3 -m supply_crate.rcon /srv/ArkServers/Servers/My-Server --save-and-wait
python3 -m supply_crate.launchline show /srv/ArkServers/Servers/My-Server
python3 -m supply_crate.backups list /srv/ArkServers/Servers/My-Server
python3 -m supply_crate.worlds list                                   # worlds that can be imported
python3 -m supply_crate.worlds import /srv/ArkServers/Servers/My-Server server:Other-Server  # server stopped
python3 -m supply_crate.newserver remove --server My-Server           # stopped server -> Archive/
```
`start.sh` refuses to start when the world is in the new save format (save version 11) and `ARK_EXTRA_OPTS` lacks
`-newsaveformat`. Set `ARK_SKIP_LAUNCH_CHECK=1` to start anyway.

## Editing the editor

The settings list lives in `editor/catalog.txt`, one setting per line:

```
key|file|category|label|type|default|min|max|step|help
TamingSpeedMultiplier|G|Taming & Breeding|Taming speed|n|1|0|50|0.5
```

`file`: `G` GameUserSettings.ini `[ServerSettings]`, `M` Game.ini, `GM` both, `G:Section` another GameUserSettings section.
`type`: `b` on/off, `n` decimal, `i` whole number, `s` text, `p` password.

The page itself is `editor/index.html` (the layout), `editor/style.css` and the JavaScript in `editor/js/`, one file per
area (`settings-pages.js`, `crafting-costs.js`, `stack-sizes.js`, `schedules.js`, `backups.js`, `mods.js`, …).
`index.html` lists the JavaScript files in load order. The build joins them into one `<script>`, so they share one
scope: a function in one file can call a function in another.

After editing anything in `editor/`:
```bash
python3 editor/build.py          # rebuilds ark-settings-editor.html
python3 editor/build.py --check  # fails if the built file is out of date
npx prettier --write editor/     # optional: formats the JavaScript and CSS (settings in .prettierrc.json)
```
Commit both the source and the rebuilt `ark-settings-editor.html`.

Tests use Python's built-in [unittest](https://docs.python.org/3/library/unittest.html), so there is nothing to
install. They need no Docker, game server, Discord or Steam: fakes on this PC stand in for all of them, and they
never touch your real settings folder. From the repo folder:
```bash
python3 -m unittest                          # all of them (about 40 seconds; GitHub runs them on every push)
python3 -m unittest -v tests.test_backups    # one file, listing each test
python3 -m unittest tests.test_schedules.CrashGuardTest   # one group
```
[pytest](https://pytest.org/) runs the same tests if you prefer it (`python3 -m pytest`), but it isn't needed.
Each test checks many named things; a failure names the check that failed (`[full: world is the backup's]`) and the
test carries on, so one run shows every failed check.

Code style: [ruff](https://docs.astral.sh/ruff/) formats and checks the Python code (settings in `pyproject.toml`).
It is a development tool only; Supply Crate itself doesn't need it. Install it with `pipx install ruff`, then
before committing run `ruff format .` and `ruff check .` (GitHub runs both on every push).

Type hints: every function has them, and [mypy](https://mypy-lang.org/) checks them (settings in `pyproject.toml`).
Also a development tool only. Install it with `pipx install mypy`, then run `mypy` in the repo folder (GitHub runs
it on every push).

## Safety rules the code follows

1. Never kill a server mid-save: SaveWorld → wait for the save file to settle → switch off arkmanager's auto-restart → end the game process (no DoExit: arkmanager treats it as a crash and restarts the server, and ARK's own exit save gets cut off). Docker grace period 5 minutes.
2. Edit `config/*.ini` (copied in at container start), never the live server INIs.
3. INI edits keep comments, order, unknown keys and repeated keys.
4. Back up files before every save (`config-backups/<date-time>/`).
5. One server action at a time; manual saves limited to one per minute.
6. A world saved with `-newsaveformat` (save version 11; every Windows Ark Server Manager server) only loads with
   `-newsaveformat`. The editor refuses to save a `server.env` without it (you can override) and `start.sh` refuses
   to start.

## Security notes

- By default the manager only listens on `localhost`. `--lan` requires `--password` (HTTP basic auth over plain HTTP:
  fine on a home network, not for the internet).
- It needs access to Docker, which is effectively root on that PC. Don't expose it beyond your LAN.
- Never commit server folders: `server.env` and the INIs contain your passwords. `.gitignore` guards the common cases.

## Built with AI assistance

Supply Crate was written with the help of an AI coding assistant. The author decided what to build and how it
should behave, tested every feature on real ARK servers, and reviewed and committed every change. Bugs are still
possible, so the tests in `tests/` and the safety rules above are part of how the code is checked. Standing
instructions for AI assistants working on this repo are in [AGENTS.md](AGENTS.md).

## Use at your own risk

Supply Crate starts, stops and restores game servers and edits their files. It is written to protect your worlds
(it saves before every stop, backs up every settings file before changing it, and never deletes a world on its
own), but software has bugs and game updates change things. **Keep your own backups of your saves and settings.**
It is provided as is, without any warranty, and the authors are not liable for lost worlds, lost data, downtime or
any other damage from using it: see sections 15 and 16 of the [license](LICENSE).

## License

Supply Crate. Copyright (C) 2026 Dreamer ([Enkendu](https://github.com/Enkendu)).

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any
later version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the
implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text.

Nothing from the game or from third-party wikis is included: item names, recipes and stack sizes are read from
the game files on your own server when you use the manager.

ARK: Survival Evolved is a trademark of Studio Wildcard. This project is not affiliated with or endorsed by
Studio Wildcard, Snail Games, or the Windows "Ark Server Manager" project.
