#!/usr/bin/env bash
# Thin wrapper: the real script lives in the ark-server-manager repo.
# Finds the repo next to this server folder (ArkServers/ark-server-manager) or one level up;
# set ARK_MANAGER_DIR to point somewhere else.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -z "${ARK_MANAGER_DIR:-}" ]; then
  for d in "$HERE/../ark-server-manager" "$HERE/../../ark-server-manager"; do
    [ -f "$d/scripts/start.sh" ] && { ARK_MANAGER_DIR="$d"; break; }
  done
fi
[ -f "${ARK_MANAGER_DIR:-}/scripts/start.sh" ] || { echo "Can't find the ark-server-manager repo. Set ARK_MANAGER_DIR."; exit 1; }
exec bash "$ARK_MANAGER_DIR/scripts/start.sh" "$HERE" "$@"
