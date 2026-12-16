#!/usr/bin/env bash
# Mutation test the Python package with mutmut (settings in pyproject.toml, [tool.mutmut]) and print the share of
# mutants the tests catch. Any run fails when a module it tested is under its floor in scripts/mutation-floors.txt;
# a run of every module also fails below MIN_SCORE. Needs mutmut and pytest (requirements-dev.txt).
# Usage: scripts/mutation-python.sh                  every module (about 35 minutes on 20 cores)
#        scripts/mutation-python.sh MODULE.py...     these modules only, e.g. supply_crate/settings.py
#        scripts/mutation-python.sh --changed [BASE] the modules changed since BASE (the last commit when none is
#                                                    given or it is unknown); with MAX_MODULES=N set, nothing
#                                                    when more than N changed (GitHub's pull requests: the nightly
#                                                    run of every module covers those)
set -euo pipefail

# The floor for a run of every module, in percent: just under the last measured score (61.1% on 2026-12-16). Raise it
# with the tests, as with coverage; never lower it to let a change in.
MIN_SCORE=60

usage() {
  sed -n '5,10p' "$0" | sed 's/^# \{0,1\}//'
}
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
cd "$(dirname "$0")/.."

files=()
if [[ "${1:-}" == "--changed" ]]; then
  base="${2:-}"
  if [[ -z "$base" || "$base" =~ ^0+$ ]] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
    base="HEAD~1"
  fi
  mapfile -t files < <(git diff --name-only --diff-filter=AM "$base" HEAD -- 'supply_crate/*.py')
  if ((${#files[@]} == 0)); then
    echo "No Python module changed since $base: nothing to mutation test."
    exit 0
  fi
  if [[ -n "${MAX_MODULES:-}" ]] && ((${#files[@]} > MAX_MODULES)); then
    echo "${#files[@]} Python modules changed since $base (more than $MAX_MODULES): not mutation tested here, as that"
    echo "takes hours. The nightly run of every module covers them once this is on main; run it now with"
    echo "scripts/mutation-python.sh, or start the mutation workflow by hand (Actions, mutation, Run workflow)."
    exit 0
  fi
else
  files=("$@")
fi

# mutmut names a mutant <module>.x<function>__mutmut_<n> (a method: <module>.xǁ<class>ǁ<method>__mutmut_<n>).
patterns=()
for file in "${files[@]}"; do
  module="${file%.py}"
  module="${module%/__init__}"
  patterns+=("${module//\//.}.x*")
done
((${#patterns[@]} == 0)) || echo "Mutation testing: ${files[*]}"

# Each mutant run starts the manager and the command-line tools as new Python processes: without saved bytecode
# each would compile the large mutated modules again and could miss the tests' start-up time limits.
unset PYTHONDONTWRITEBYTECODE
mutmut run ${MUTMUT_CHILDREN:+--max-children "$MUTMUT_CHILDREN"} "${patterns[@]}"
if ((${#files[@]} == 0)); then
  mapfile -t files < <(git ls-files 'supply_crate/*.py')
  exec python3 scripts/mutation_scores.py --min-score "$MIN_SCORE" "${files[@]}"
fi
exec python3 scripts/mutation_scores.py "${files[@]}"
