# Server folder template

Copy this folder to your servers folder (e.g. `/srv/ArkServers/Servers/My-Server/`), then:

1. Edit `compose.yaml`: `name`, `container_name`, `SERVER_MAP`, and the four ports (unique per server).
2. `cp server.env.example server.env` and fill in the session name and passwords.
3. Optional: replace `config/GameUserSettings.ini` and `config/Game.ini` with your own.
4. `./start.sh` and watch it boot: `docker logs -f <container_name>`.

`start.sh` / `stop.sh` here are thin wrappers that call `scripts/` in the ark-server-manager repo
(found automatically at `../ark-server-manager` or `../../ark-server-manager`; override with `ARK_MANAGER_DIR`).

| Command | What it does |
|---|---|
| `./start.sh` | Start (updates the game and mods first) |
| `./stop.sh` | Warn players for 5 minutes, save, wait for the save to finish, stop |
| `./stop.sh 0` | Same, no warning |
| `./stop.sh --force` | Server not answering (e.g. still booting): Docker stop; the container saves on the way out |
| `PYTHONPATH=/srv/ArkServers/ark-server-manager python3 -m supply_crate.rcon . ListPlayers` | Any RCON command |

Never stop with `docker stop` / `docker compose down` while players are on: use `./stop.sh`.

What's in a running server folder (none of it belongs in git):
`server.env` (passwords), `config/` (INIs, also contain passwords), `data/` (game files, saves,
backups, logs), `config-backups/` (made by the editor), `manager-last-action.log`.
