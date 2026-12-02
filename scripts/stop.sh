#!/usr/bin/env bash
# Safe stop: warn players, save, wait until the save file has finished writing, then end the
# server WITHOUT a second save and without it being restarted.
#   stop.sh <server-folder>           5-minute warning
#   stop.sh <server-folder> 0         no warning
#   stop.sh <server-folder> --force   RCON not working (e.g. still booting): Docker stops it; the container saves on the way out
#
# Why not DoExit: arkmanager (inside the container) restarts the server whenever it exits while
# its .autorestart file exists, and only "arkmanager stop" removes that file - so DoExit looks
# like a crash and the server boots again. ARK's own shutdown also starts a second save, which
# arkmanager kills after 20 s (leaving a partial <Map>.tmp). Our save is already verified
# complete, so we switch auto-restart off and end the game process directly.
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

# 1) Turn off arkmanager's auto-restart (the same file "arkmanager stop" removes).
if ! docker exec -u steam "$C" sh -c 'rm -f /app/server/ShooterGame/Saved/.autorestart*'; then
  echo "Couldn't turn off auto-restart inside $C. NOT stopping (the world is saved)."
  restore; exit 1
fi

# 2) Backup of the fresh save, if the container is set to back up on stop.
if [ "$(compose_env BACKUP_ON_STOP)" = "true" ]; then
  echo "Backing up the fresh save..."
  if docker exec -u steam "$C" arkmanager backup @main >/dev/null 2>&1; then
    echo "Backup done."
  else
    echo "Backup failed (the save itself is fine); continuing."
  fi
fi

# 3) Never cut off a save: if an autosave started meanwhile, wait until <Map>.tmp stops changing.
tmp="$SAVE_DIR/$MAP.tmp"
for i in $(seq 1 60); do
  [ -n "$MAP" ] && [ -f "$tmp" ] || break
  age=$(( $(date +%s) - $(stat -c %Y "$tmp" 2>/dev/null || echo 0) ))
  [ "$age" -ge 10 ] && break
  [ "$i" -eq 1 ] && echo "A save is being written; waiting for it to finish..."
  sleep 2
done

# 4) End the game process at once: no second save, nothing to cut off.
docker exec -u steam "$C" pkill -KILL -f ShooterGameServer >/dev/null 2>&1 || true

# With auto-restart off, arkmanager and the container exit by themselves within a few seconds.
for i in $(seq 1 30); do
  is_running || { echo "Stopped cleanly."; exit 0; }
  sleep 2
done
echo "Container is still up after the server ended; asking Docker to stop it."
docker stop -t 300 "$C"
