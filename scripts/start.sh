#!/usr/bin/env bash
# Start an ARK server.   Usage: start.sh <server-folder>
set -euo pipefail
if [ $# -lt 1 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
  echo "Usage: start.sh <server-folder>"
  exit 2
fi
# shellcheck source=scripts/common.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh" "$1"
cd "$SERVER_DIR"
# compose.yaml reads server.env (env_file), and the manager needs its ADMIN_PASSWORD for RCON.
if [ ! -f server.env ]; then
  echo "Not started: there is no server.env in $SERVER_DIR. Copy server.env.example from the repo's templates/server/ and fill it in."
  exit 1
fi
# Refuse to start when the launch line can't load the saved world (e.g. a -newsaveformat world without the switch:
# ARK would fail to load it, fall back to an older save and crash-loop). ARK_SKIP_LAUNCH_CHECK=1 skips this.
if [ "${ARK_SKIP_LAUNCH_CHECK:-0}" != 1 ] && command -v python3 >/dev/null 2>&1; then
  rc=0; python3 -m supply_crate.launchline check "$SERVER_DIR" || rc=$?
  if [ "$rc" -eq 3 ]; then
    echo "Not started. Fix the launch options in server.env (ARK_EXTRA_OPTS), or run with ARK_SKIP_LAUNCH_CHECK=1 to start anyway."
    exit 1
  elif [ "$rc" -ne 0 ]; then
    echo "(Launch line check couldn't run, exit $rc; starting anyway.)"
  fi
fi
docker compose up -d --force-recreate
docker update --restart unless-stopped "$C" >/dev/null
echo "Starting $SESSION. First boot after an update can take 5-15 minutes."
echo "Follow along: docker logs -f $C"
