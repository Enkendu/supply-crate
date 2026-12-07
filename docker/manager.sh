#!/usr/bin/env bash
# Run Supply Crate's manager in a Docker container (optional: `python3 ark-manager.py` in a terminal still works).
# Writes this PC's values (your user, the docker group, the servers folder, the settings folder) to docker/.env, so
# plain `docker compose up -d` in docker/ works too, and passes the rest to docker compose. See docs/docker.md.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: docker/manager.sh up | down | restart | logs | status | update | setup
  up       build the image if needed and start the manager in the background (it starts again after a reboot)
  down     stop the manager and remove its container (servers keep running; settings are kept)
  restart  stop and start it again
  logs     follow its output (Ctrl+C stops following, not the manager)
  status   show whether it is running
  update   rebuild the image from this folder (after a git pull) and start the new one
  setup    only write docker/.env (the others write it too); then `docker compose up -d` in docker/ works as well
Optional settings, as environment variables: ARK_SERVERS_ROOT, ARK_MANAGER_CONFIG, ARK_MANAGER_PORT (8080),
ARK_MANAGER_PASSWORD.
EOF
}

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$REPO/docker/compose.yaml")

# The same default as the manager's own (supply_crate/settings.py): Servers/ next to the repo, else its parent.
default_root() {
  local parent
  parent="$(dirname "$REPO")"
  if [ -d "$parent/Servers" ]; then echo "$parent/Servers"; else echo "$parent"; fi
}

setup_env() {
  ARK_SERVERS_ROOT="$(cd "${ARK_SERVERS_ROOT:-$(default_root)}" && pwd)"
  # The folder that holds the servers and Archive/ (where Remove server moves a server folder), as the manager
  # finds it (supply_crate/worlds.py ark_root): mounted whole, so a move stays on this PC's disk.
  if [ -d "$ARK_SERVERS_ROOT/Archive" ] && [ ! -d "$(dirname "$ARK_SERVERS_ROOT")/Archive" ]; then
    ARK_HOME_DIR="$ARK_SERVERS_ROOT"
  else
    ARK_HOME_DIR="$(dirname "$ARK_SERVERS_ROOT")"
  fi
  ARK_MANAGER_CONFIG_DIR="${ARK_MANAGER_CONFIG:-$HOME/.config/ark-server-manager}"
  [ -d "$ARK_MANAGER_CONFIG_DIR" ] || (umask 077 && mkdir -p "$ARK_MANAGER_CONFIG_DIR")
  ARK_MANAGER_CONFIG_DIR="$(cd "$ARK_MANAGER_CONFIG_DIR" && pwd)"
  PUID="$(id -u)"
  PGID="$(id -g)"
  DOCKER_GID="$(stat -c %g /var/run/docker.sock)"
  ARK_MANAGER_PORT="${ARK_MANAGER_PORT:-8080}"
  write_env_file
  export ARK_MANAGER_PASSWORD="${ARK_MANAGER_PASSWORD:-}"
}

# docker/.env, which docker compose reads by itself. The password stays out of it: give it in the environment.
write_env_file() {
  {
    echo "# Written by docker/manager.sh for this PC; run it again (docker/manager.sh setup) to update."
    env_line ARK_SERVERS_ROOT "$ARK_SERVERS_ROOT"
    env_line ARK_HOME_DIR "$ARK_HOME_DIR"
    env_line ARK_MANAGER_CONFIG_DIR "$ARK_MANAGER_CONFIG_DIR"
    env_line PUID "$PUID"
    env_line PGID "$PGID"
    env_line DOCKER_GID "$DOCKER_GID"
    env_line ARK_MANAGER_PORT "$ARK_MANAGER_PORT"
  } >"$REPO/docker/.env.new"
  mv "$REPO/docker/.env.new" "$REPO/docker/.env"
}

# One NAME='value' line; single quotes keep the value exactly as it is (no $ expansion by docker compose).
env_line() {
  if [[ "$2" == *"'"* ]]; then
    echo "$1 can't contain a ' (docker/.env quotes it with them): $2" >&2
    return 1
  fi
  echo "$1='$2'"
}

running() {
  [ "$(docker ps -q --filter name=^supply-crate-manager$)" != "" ]
}

# Refuse to start a second manager: two would both run the schedules and the Discord bot.
port_free() {
  if (exec 3<>"/dev/tcp/127.0.0.1/$ARK_MANAGER_PORT") 2>/dev/null; then
    echo "Something already answers on port $ARK_MANAGER_PORT: is the manager running in a terminal?" >&2
    echo "Stop that one first (Ctrl+C in its terminal), then run this again." >&2
    return 1
  fi
}

start() {
  port_free
  "${COMPOSE[@]}" up -d
  echo "Supply Crate is starting: open http://localhost:$ARK_MANAGER_PORT"
}

[ $# -eq 1 ] || {
  usage >&2
  exit 2
}
case "$1" in
  up | down | restart | logs | status | update | setup) ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac
setup_env
case "$1" in
  up)
    if running; then echo "It is already running: http://localhost:$ARK_MANAGER_PORT"; else start; fi
    ;;
  down) "${COMPOSE[@]}" down ;;
  restart)
    "${COMPOSE[@]}" down
    start
    ;;
  logs) "${COMPOSE[@]}" logs -f --tail 200 ;;
  status)
    if running; then echo "Running: http://localhost:$ARK_MANAGER_PORT"; else echo "Not running."; fi
    ;;
  update)
    "${COMPOSE[@]}" build --pull
    "${COMPOSE[@]}" down
    start
    ;;
  setup) echo "Wrote $REPO/docker/.env: \`docker compose up -d\` in docker/ now starts the manager too." ;;
esac
