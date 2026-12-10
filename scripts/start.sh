#!/usr/bin/env bash
# Start an ARK server.   Usage: start.sh <server-folder>
# The work is done in Python (supply_crate/control.py, which has the tests); this wrapper stays because every server
# folder's ./start.sh calls it.
set -euo pipefail
MANAGER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$MANAGER_DIR${PYTHONPATH:+:$PYTHONPATH}"  # so `python3 -m supply_crate.…` works from any folder
exec python3 -m supply_crate.control start "$@"
