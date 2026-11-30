#!/usr/bin/env bash
# Safe stop: warn players, save, wait until the save file has finished writing, then exit WITHOUT a second save.
#   stop.sh <server-folder>           5-minute warning
#   stop.sh <server-folder> 0         no warning
#   stop.sh <server-folder> --force   RCON not working (e.g. still booting): Docker stops it; the container saves on the way out
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh" "${1:-}"
shift || true

is_running || { echo "$C is not running."; exit 0; }

if [ "${1:-}" = "--force" ]; then
  echo "Force stop: Docker stop with a 5-minute grace period."
  docker update --restart no "$C" >/dev/null
  docker stop -t 300 "$C"; exit $?
fi
WARN_MIN="${1:-5}"

if ! out=$("${RCON[@]}" --check); then
  echo "Can't reach the server over RCON: $out"
  echo "If the server is still starting, wait and try again. Otherwise use: ./stop.sh --force"
  exit 1
fi

# Don't let Docker restart the container when the server exits below.
docker update --restart no "$C" >/dev/null
restore() { docker update --restart unless-stopped "$C" >/dev/null; }

if [ "$WARN_MIN" -gt 0 ] 2>/dev/null; then
  for m in $(seq "$WARN_MIN" -1 1); do
    "${RCON[@]}" "ServerChat Server restarting in $m minute(s). Find a safe spot!" >/dev/null || true
    echo "Warned players: $m minute(s) left"
    sleep 60
  done
fi
"${RCON[@]}" "ServerChat Saving the world and shutting down now." >/dev/null || true

echo "Saving world..."
if ! "${RCON[@]}" --save-and-wait; then
  echo "Save did not finish cleanly. NOT stopping. Check: docker logs $C"
  restore; exit 1
fi

# DoExit closes the server immediately without saving again.
"${RCON[@]}" DoExit >/dev/null 2>&1 || true
for i in $(seq 1 90); do
  is_running || { echo "Stopped cleanly."; exit 0; }
  sleep 2
done
echo "Server didn't exit after DoExit; asking Docker to stop it (5-minute grace)."
docker stop -t 300 "$C"
