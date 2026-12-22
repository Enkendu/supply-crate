# Supply Crate

*A web manager for ARK: Survival Evolved dedicated servers on Linux.*

Free and self-hosted. Each server runs in Docker; Supply Crate gives you one web page to set up, start, stop,
configure and back up all of them, from any PC on your network.

![The settings editor: a server's Taming & Breeding settings, changed ones highlighted](docs/screenshot.png)

- **Settings editor**: about 270 settings with readable names, grouped by topic and searchable. It edits your
  INI files in place (comments and unknown lines kept) and backs them up before every save.
- **Safe start, stop and restart**: in-game countdown, save, and wait until the save has finished. Force stop for a
  server stuck in a crash loop.
- **Schedules**: daily restarts and restarts for mod and game updates, with a countdown or waiting until everyone has
  left. A **crash guard** stops a server that keeps crashing. Timed in-game messages, and the Message of the day
  shown in game without a restart.
- **Backups**: back up now, restore any backup. The world it replaces is kept as an undo point. See the space each
  kind of backup takes, and optionally keep only the newest few undo points.
- **New server wizard** and **world import**, including worlds from an older server install, and **Clone this
  server** (its settings and mods, new ports and passwords, an empty world or a copy of its world).
- **Mods** with details and search from the Steam Workshop; **crafting costs**, **stack sizes**, **engrams**,
  **loot crates** and **dino spawns** editors that know the items and creatures of the game and of the server's
  mods.
- **Clusters**: link servers so players can move between maps, with every file change shown first.
- **Presets**: copy settings from one server to another, or keep a set of settings to use again; you see every
  change before it is made. Switch a server to a preset (such as a breeding weekend) and back in one go from the
  header, or on a calendar (every week or once), and share presets as files.
- **Players & RCON console** (with your own one-click command buttons, the join list, the admin list, the ban list
  with Unban, and a player history: last seen, playtime, most players online each day), live server log, the
  server's full launch line.
- **Discord bot** (optional): `/status`, `/players`, `/start`, `/stop`, `/restart`, `/save` and `/backup` from Discord, and alerts for
  crashes, restarts, updates, starts and stops, and (if you switch them on) low disk space, preset calendar
  switches and players joining or leaving.
- **All servers**: save, back up or restart every server in one go, one after another (busy servers are skipped).
- **Disk and memory**: free space on the servers' drive and memory use per running server (Backups page); the
  header warns when the drive runs low.

Python standard library only: nothing to install besides Docker. In use on a few private servers; issues and ideas
are welcome.

## Requirements

- Linux with Docker and the Docker Compose plugin. Your user must be in the `docker` group (`docker ps` works
  without sudo).
- Python 3.11 or newer.
- About 12 GB of free memory per running server, and about 20 GB of disk per server plus mods.

## Install and run

```bash
mkdir -p ~/ArkServers && cd ~/ArkServers        # any folder you like
git clone https://github.com/Enkendu/supply-crate.git ark-server-manager
python3 ark-server-manager/ark-manager.py       # then open http://localhost:8080
```

- From other devices on your network: add `--lan --password 'pick-one'`.
- To start it at boot, see the comments at the top of `ark-manager.service`.
- Or run it in a Docker container instead (optional): `ark-server-manager/docker/manager.sh up`. It starts in the
  background and again after a reboot; see [docs/docker.md](docs/docker.md). Running it in a terminal keeps
  working the same way.

## Add a server

In the manager, pick **+ New server…** in the server list. It picks free ports, generates passwords and writes a
server folder in `ArkServers/Servers/`. Press **Start**; the first start downloads the game (about 20 GB).

Each server runs in the [hermsi/ark-server](https://github.com/Hermsi1337/docker-ark-server) Docker image, which
installs, updates and runs the game with [arkmanager](https://github.com/arkmanager/ark-server-tools). Supply Crate
builds on both: see [Thanks](#thanks).

Each server folder also works on its own, without the manager:

```
ArkServers/Servers/My-Server/
    compose.yaml       the container, ports and map
    server.env         session name, passwords, mods, launch options (these win over the INI files)
    config/            GameUserSettings.ini and Game.ini, copied into the server at every start
    start.sh           start the server
    stop.sh            5-minute warning, save, stop   (stop.sh 0: no warning; stop.sh --force: no save)
    data/              game files, saves, backups, logs
```

The tools in `supply_crate/` also run from a terminal in the repo folder (`rcon`, `backups`, `launchline`,
`newserver`, `worlds`, `workshop`, `gamedata`): `python3 -m supply_crate.rcon --help`.

## Good to know

- A world saved with `-newsaveformat` only loads with `-newsaveformat`.
  The editor won't save settings that drop it unless you override, and `start.sh` won't start such a server (set
  `ARK_SKIP_LAUNCH_CHECK=1` to start anyway).
- Supply Crate never deletes a world on its own: a restore or import keeps the old world as an undo point, and
  removing a server moves its folder to `ArkServers/Archive/`. Undo points are only deleted when you delete them, or
  by the clean-up on the Backups page if you switch it on (it always keeps the newest one and logs each deletion).
- `server.env` and the INI files contain your passwords. Never put a server folder in git.

## Safety rules the code follows

1. Never stop a server mid-save: save, wait for the save file to settle, then end the game (Docker gives it 5
   minutes).
2. Edit `config/*.ini` (copied in at every start), never the live server INIs. Keep comments, order, unknown and
   repeated keys.
3. Back up files before every save (`config-backups/<date-time>/`).
4. One action per server at a time; manual saves at most once a minute.
5. Never start a `-newsaveformat` world without `-newsaveformat`.

## Security

- The manager listens on `localhost` only, unless you use `--lan`, which needs `--password` (plain HTTP: fine on a
  home network, not for the internet).
- It needs Docker, which is effectively root on that PC. Don't make it reachable from the internet. The Discord bot
  only connects out to Discord.
- Away from home? Connect to your home network with a VPN (for example WireGuard) and open the manager as usual.
  Supply Crate has no internet-facing mode, on purpose.
- Other websites open in the same browser can't use the manager: it refuses changes that come from another site's
  page, and its page runs only its own script (a Content-Security-Policy) and can't be shown inside another site.
- Found a security problem? Please report it privately: see [SECURITY.md](SECURITY.md).

## Development

Code layout, tests and code style are in [CONTRIBUTING.md](CONTRIBUTING.md); how the parts fit together in
[docs/architecture.md](docs/architecture.md), the manager's HTTP API in [docs/api.md](docs/api.md), and the big
choices in [docs/decisions/](docs/decisions/). What changed in each version is in [CHANGELOG.md](CHANGELOG.md). Supply Crate was written with the help
of an AI coding assistant; the author decided what to build, tested every feature on real servers, and reviewed
every change. Instructions for AI assistants are in [AGENTS.md](AGENTS.md).

## Use at your own risk

Supply Crate starts, stops and restores game servers and edits their files. It is written to protect your worlds,
but software has bugs and game updates change things. **Keep your own backups of your saves and settings.** It is
provided as is, without any warranty: see sections 15 and 16 of the [license](LICENSE).

## Thanks

Supply Crate stands on the work of two open-source projects, and we're grateful to their authors:

- [docker-ark-server](https://github.com/Hermsi1337/docker-ark-server) by Hermsi1337, the Docker image every server
  runs in (MIT license).
- [ARK Server Tools (arkmanager)](https://github.com/arkmanager/ark-server-tools), first written by FezVrasta, which
  that image uses to install, update and run the game (MIT license).

Supply Crate only uses their image and tools as they are published; none of their code is copied into this repo.

## License

Copyright (C) 2026 Dreamer ([Enkendu](https://github.com/Enkendu)). Free software under the
[GNU General Public License v3 or later](LICENSE).

Nothing from the game or from third-party wikis is included: item names, recipes, stack sizes, engrams, crate loot and
spawns are read from the game and mod files on your own server. ARK: Survival Evolved is a trademark of Studio Wildcard. This project is not
affiliated with or endorsed by Studio Wildcard or Snail Games.
