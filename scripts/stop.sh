#!/usr/bin/env bash
# Safe stop: warn players, save, wait until the save file has finished writing, then end the
# server WITHOUT a second save and without it being restarted.
#   stop.sh <server-folder>           5-minute warning
#   stop.sh <server-folder> 0         no warning
#   stop.sh <server-folder> --force   RCON not working (e.g. crash loop): no warning, NO save, stop at once
# The work is done in Python (supply_crate/control.py, which has the tests and explains each step); this wrapper
# stays because every server folder's ./stop.sh calls it.
set -euo pipefail
MANAGER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$MANAGER_DIR${PYTHONPATH:+:$PYTHONPATH}"  # so `python3 -m supply_crate.…` works from any folder
exec python3 -m supply_crate.control stop "$@"
