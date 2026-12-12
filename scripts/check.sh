#!/usr/bin/env bash
# Run every check GitHub runs, and the tests, from the repo folder.   Usage: scripts/check.sh [--fix | --quick]
#   --fix    format the Python, JavaScript and CSS first (ruff format, ruff check --fix, prettier --write)
#   --quick  everything but the slow parts (the browser test and the Python tests): the git hook's check before
#            each commit (scripts/install-hooks.sh)
# Needs ruff, mypy, Node.js (npm ci once) and ShellCheck; coverage.py is used for the tests when it is installed,
# and Firefox or Chrome for the browser test (see tests/browser/pages.test.mjs).
set -euo pipefail
fix=0 quick=0
case "${1:-}" in
  "") ;;
  --fix) fix=1 ;;
  --quick) quick=1 ;;
  *)
    echo "Usage: scripts/check.sh [--fix | --quick]"
    exit 2
    ;;
esac
cd "$(dirname "${BASH_SOURCE[0]}")/.."

for tool in ruff mypy npm shellcheck; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool (see CONTRIBUTING.md)"; exit 1; }
done
[ -d node_modules ] || { echo "Missing: node_modules (run: npm ci)"; exit 1; }

step() { echo; echo "== $*"; }

if [ "$fix" = 1 ]; then
  step "Formatting"
  ruff format .
  ruff check --fix .
  npx prettier --write --log-level warn editor/
  python3 editor/build.py
  python3 scripts/api_docs.py
fi

step "Python style (ruff)"
ruff format --check .
ruff check .
step "Python types (mypy)"
mypy
step "Settings editor is built from its source"
python3 editor/build.py --check
step "docs/api.md lists every request (scripts/api_docs.py)"
python3 scripts/api_docs.py --check
step "JavaScript, CSS and HTML (ESLint, Stylelint, html-validate, Prettier)"
npm run --silent lint
step "JavaScript types (tsc)"
npm run --silent typecheck
step "JavaScript tests (node --test)"
npm run --silent test
step "No repeated code (scripts/find_duplicates.py)"
python3 scripts/find_duplicates.py
step "Shell scripts (ShellCheck)"
shellcheck -x scripts/*.sh templates/server/*.sh docker/*.sh .githooks/*
if [ "$quick" = 1 ]; then
  echo
  echo "Quick checks passed (scripts/check.sh without --quick also runs the browser test and the Python tests)."
  exit 0
fi
step "Every page in a browser (skipped without Firefox or Chrome)"
npm run --silent test:browser
step "Tests"
if python3 -c "import coverage" 2>/dev/null; then
  python3 -m coverage erase
  python3 -m coverage run -m tests.shuffled
  python3 -m coverage combine --quiet
  python3 -m coverage report
else
  echo "(coverage.py not installed: running the tests without the coverage minimum)"
  python3 -m tests.shuffled
fi
echo
echo "All checks passed."
