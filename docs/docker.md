# Running the manager in Docker (optional)

Supply Crate's manager runs in a terminal (`python3 ark-manager.py`). It can also run in a Docker container,
which starts it in the background and again after a reboot. Both ways run the same code with the same settings
(`~/.config/ark-server-manager`), so you can switch between them at any time. Run only one at a time.

## Start it

From the repo folder:

```bash
docker/manager.sh up
```

The first time, this builds the image (a minute or two). Then open http://localhost:8080 as usual.

| Command | What it does |
|---|---|
| `docker/manager.sh up` | Build the image if needed and start the manager in the background. It starts again after a reboot. |
| `docker/manager.sh down` | Stop the manager and remove its container. The game servers keep running; settings are kept. |
| `docker/manager.sh restart` | Stop it and start it again. |
| `docker/manager.sh logs` | Follow its output (Ctrl+C stops following, not the manager). |
| `docker/manager.sh status` | Say whether it is running. |
| `docker/manager.sh update` | After a `git pull`: rebuild the image from the repo folder and start the new one. |
| `docker/manager.sh setup` | Only write `docker/.env` (see below). |

`up` refuses to start while something else answers on the manager's port, for example the manager running in a
terminal: two managers would both run the schedules and the Discord bot. Stop the other one first.

## With docker compose itself

Each command above also writes this PC's values (your user, the docker group, the folders, the port) to
`docker/.env`, which docker compose reads by itself. After that, plain docker compose works in the `docker/`
folder, for example:

```bash
cd docker
docker compose up -d
```

Without `docker/.env`, docker compose stops with "run docker/manager.sh setup first". Run `docker/manager.sh
setup` again after changing a setting below. The password is not written to the file: if you use one, set
`ARK_MANAGER_PASSWORD` in front of `docker compose` too.

A second manager never runs: the manager itself stops at once with "Port 8080 is already in use" while another
one has its port. Started with plain `docker compose up -d`, the container keeps trying (Docker restarts it,
waiting longer each time) and starts once the other manager has stopped; `docker compose down` stops it trying.

## Settings

The script works out everything for this PC. To change something, set it in front of the command:

| Variable | Default |
|---|---|
| `ARK_SERVERS_ROOT` | `Servers/` next to the repo folder if it exists, else the repo folder's parent (as in a terminal) |
| `ARK_MANAGER_CONFIG` | `~/.config/ark-server-manager` |
| `ARK_MANAGER_PORT` | `8080` |
| `ARK_MANAGER_PASSWORD` | none |

For example: `ARK_MANAGER_PORT=8090 docker/manager.sh up`. Use the same values each time you run the script: it
writes them to `docker/.env` each time.

## How it works

- The container uses the PC's network (`network_mode: host`), so the page is on `127.0.0.1` only, as in a
  terminal, and the manager reaches each server's RCON port on localhost. No port is published.
- It runs as your user, with the `docker` group, and talks to Docker through `/var/run/docker.sock`. Anyone who
  can use Docker can already do everything the manager does.
- The folder that holds the servers folder and `Archive/` is mounted at the same path as on the PC. The servers'
  `docker compose` files use paths relative to their folder, and Docker looks those up on the PC; Remove server
  moves a server folder into `Archive/` on the same disk.
- It sees the PC's processes (`pid: host`) for the launch line and the crash guard, and uses the PC's time zone
  (`/etc/localtime`) for the schedules.
- The image holds a copy of the manager's code. `git pull` alone doesn't change it: run `docker/manager.sh update`.

To go back to the terminal: `docker/manager.sh down`, then `python3 ark-manager.py`.
