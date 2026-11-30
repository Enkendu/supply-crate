#!/usr/bin/env bash
# Start an ARK server.   Usage: start.sh <server-folder>
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh" "${1:-}"
cd "$SERVER_DIR"
docker compose up -d --force-recreate
docker update --restart unless-stopped "$C" >/dev/null
echo "Starting $SESSION. First boot after an update can take 5-15 minutes."
echo "Follow along: docker logs -f $C"
