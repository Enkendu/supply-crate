# shellcheck shell=bash
# shellcheck disable=SC2034  # MAP, SAVE_DIR and RCON are used by the scripts that source this file
# Shared helpers for start.sh / stop.sh. Usage: source common.sh <server-folder>
[ -d "${1:-}" ] || { echo "No server folder: ${1:-(none given)}" >&2; exit 2; }
SERVER_DIR="$(cd "$1" && pwd)"
MANAGER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$MANAGER_DIR${PYTHONPATH:+:$PYTHONPATH}"  # so `python3 -m supply_crate.…` works from any folder
[ -f "$SERVER_DIR/compose.yaml" ] || { echo "No compose.yaml in $SERVER_DIR"; exit 1; }
C=$(sed -nE 's/^[[:space:]]*container_name:[[:space:]]*"?([^"[:space:]]+)"?.*/\1/p' "$SERVER_DIR/compose.yaml" | head -1)
[ -n "$C" ] || { echo "compose.yaml in $SERVER_DIR has no container_name"; exit 1; }
SESSION=$(sed -nE 's/^SESSION_NAME=(.*)$/\1/p' "$SERVER_DIR/server.env" 2>/dev/null | head -1 || true)
SESSION=${SESSION:-$C}
MAP=$(sed -nE 's/^[[:space:]]*SERVER_MAP:[[:space:]]*"?([^"[:space:]]+)"?.*/\1/p' "$SERVER_DIR/compose.yaml" | head -1)
SAVE_DIR="$SERVER_DIR/data/server/ShooterGame/Saved/SavedArks"
RCON=(python3 -m supply_crate.rcon "$SERVER_DIR")
is_running() { docker ps --format '{{.Names}}' | grep -qx "$C"; }
# compose.yaml setting, e.g. compose_env BACKUP_ON_STOP -> true
compose_env() { sed -nE "s/^[[:space:]]*$1:[[:space:]]*\"?([^\"[:space:]]*)\"?.*/\1/p" "$SERVER_DIR/compose.yaml" | head -1; }
