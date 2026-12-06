#!/usr/bin/env bash
# Safe stop: warn players, save, wait until the save file has finished writing, then end the
# server WITHOUT a second save and without it being restarted.
#   stop.sh <server-folder>           5-minute warning
#   stop.sh <server-folder> 0         no warning
#   stop.sh <server-folder> --force   RCON not working (e.g. crash loop): no warning, NO save, stop at once
#
# Why not DoExit: arkmanager (inside the container) restarts the server whenever it exits while
# its .autorestart file exists, and only "arkmanager stop" removes that file - so DoExit looks
# like a crash and the server boots again. ARK's own shutdown also starts a second save, which
# arkmanager kills after 20 s (leaving a partial <Map>.tmp). Our save is already verified
# complete, so we switch auto-restart off and end the game process directly.
set -euo pipefail
if [ $# -lt 1 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
  echo "Usage: stop.sh <server-folder> [<warning minutes, default 5> | --force]"
  exit 2
fi
# shellcheck source=scripts/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh" "$1"
shift

if ! is_running; then
  # A crash-looping container can be between restarts: make sure Docker doesn't bring it back.
  if [ "${1:-}" = "--force" ]; then docker update --restart no "$C" >/dev/null 2>&1 || true; fi
  echo "$C is not running."; exit 0
fi

# Never cut off a save: if one is being written, wait until <Map>.tmp stops changing (max 2 minutes).
wait_for_save() {
  local tmp="$SAVE_DIR/$MAP.tmp" i age
  for i in $(seq 1 60); do
    if [ -z "$MAP" ] || [ ! -f "$tmp" ]; then return 0; fi
    age=$(( $(date +%s) - $(stat -c %Y "$tmp" 2>/dev/null || echo 0) ))
    if [ "$age" -ge 10 ]; then return 0; fi
    if [ "$i" -eq 1 ]; then echo "A save is being written; waiting for it to finish..."; fi
    sleep 2
  done
}

if [ "${1:-}" = "--force" ]; then
  # For a server that can't answer RCON, e.g. stuck in a crash loop. No warning and NO save: a crash-looping
  # server has nothing worth saving, and a save could even write a fallback (older) world over the real one.
  echo "Force stop: no warning and no save."
  if [ -f "$SAVE_DIR/$MAP.ark" ]; then
    echo "Last save: $(date -r "$SAVE_DIR/$MAP.ark" '+%Y-%m-%d %H:%M:%S'). Anything since then is not saved."
  fi
  # 1) Stop Docker restarting the container (that is what keeps a crash loop going).
  docker update --restart no "$C" >/dev/null || echo "Couldn't change the restart policy; continuing."
  # 2) If the game is running: don't cut off a save, switch off arkmanager's auto-restart, end the game.
  if docker exec -u steam "$C" pgrep -x ShooterGameServ >/dev/null 2>&1; then
    wait_for_save
    docker exec -u steam "$C" sh -c 'rm -f /app/server/ShooterGame/Saved/.autorestart*' >/dev/null 2>&1 \
      || echo "Couldn't switch off auto-restart inside the container; stopping the container anyway."
    docker exec -u steam "$C" pkill -KILL -x ShooterGameServ >/dev/null 2>&1 || true
    echo "Game process ended."
  else
    echo "The game isn't running right now (between crashes, updating or starting)."
  fi
  # 3) Stop the container. arkmanager's shutdown finds no game to save; Docker kills it after 60 s at most.
  if ! docker stop -t 60 "$C" >/dev/null; then
    echo "docker stop failed. Check: docker ps -a"; exit 1
  fi
  echo "Stopped $SESSION (forced, not saved). Start it again with Start or ./start.sh"
  exit 0
fi
WARN_MIN="${1:-5}"

if ! out=$("${RCON[@]}" --check); then
  echo "Can't reach the server over RCON: $out"
  echo "If the server is still starting, wait and try again. Otherwise use: ./stop.sh --force"
  exit 1
fi

# Don't let Docker restart the container when the server exits below.
docker update --restart no "$C" >/dev/null || true
restore() { docker update --restart unless-stopped "$C" >/dev/null || true; }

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

# 3) Never cut off a save: if an autosave started meanwhile, wait until it has finished.
wait_for_save

# 4) End the game process at once: no second save, nothing to cut off.
docker exec -u steam "$C" pkill -KILL -f ShooterGameServer >/dev/null 2>&1 || true

# With auto-restart off, arkmanager and the container exit by themselves within a few seconds.
for i in $(seq 1 30); do
  is_running || { echo "Stopped cleanly."; exit 0; }
  sleep 2
done
echo "Container is still up after the server ended; asking Docker to stop it."
docker stop -t 300 "$C"
