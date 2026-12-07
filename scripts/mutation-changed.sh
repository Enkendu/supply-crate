#!/usr/bin/env bash
# Mutation test the editor modules changed since a commit (the last commit when none is given or it is unknown).
# Usage: scripts/mutation-changed.sh [BASE_COMMIT]
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Usage: scripts/mutation-changed.sh [BASE_COMMIT]"
  exit 0
fi
cd "$(dirname "$0")/.."

base="${1:-}"
if [[ -z "$base" || "$base" =~ ^0+$ ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  base="HEAD~1"
fi

mapfile -t changed < <(git diff --name-only --diff-filter=AM "$base" HEAD -- 'editor/js/*.js')
if ((${#changed[@]} == 0)); then
  echo "No editor module changed since $base: nothing to mutation test."
  exit 0
fi
echo "Mutation testing: ${changed[*]}"
mutate="$(IFS=,; echo "${changed[*]}")"
exec npx stryker run --mutate "$mutate"
