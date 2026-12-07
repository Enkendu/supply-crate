#!/usr/bin/env bash
# Turn on (or off) the optional git hooks in .githooks/: the quick checks before each commit and every check
# before each push.   Usage: scripts/install-hooks.sh [--off]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
case "${1:-}" in
  "")
    git config core.hooksPath .githooks
    echo "On: quick checks before each commit, every check before each push (skip once with --no-verify)."
    ;;
  --off)
    git config --unset core.hooksPath || true
    echo "Off: git runs no checks of its own; GitHub still runs them all."
    ;;
  *)
    echo "Usage: scripts/install-hooks.sh [--off]"
    exit 2
    ;;
esac
