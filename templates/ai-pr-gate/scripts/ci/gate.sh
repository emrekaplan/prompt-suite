#!/usr/bin/env bash
# Single entrypoint for every gate check; CI jobs and local runs call the SAME subcommands.
# Usage: scripts/ci/gate.sh <check|group> [...]
#   groups: supply | sast | selftest | all
# Env:    BASE_SHA (default: merge-base with origin/main), EVIDENCE_DIR (gate-evidence)
# Runs every requested check even if an earlier one fails, then exits 1 if any failed.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
: "${BASE_SHA:=$(git merge-base origin/main HEAD)}"
: "${EVIDENCE_DIR:=gate-evidence}"
export BASE_SHA EVIDENCE_DIR
mkdir -p "$EVIDENCE_DIR"
export PYTHONPATH="scripts/ci${PYTHONPATH:+:$PYTHONPATH}"

if [[ -z "${CI:-}" && -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "[gate] WARNING: uncommitted changes are NOT evaluated by diff-scoped checks. Commit first." >&2
fi

# rc <check-name> <timeout-seconds> <command...>: run via run_check.py, which writes the evidence record
rc() { local name="$1" timeout="$2"; shift 2; python3 scripts/ci/run_check.py --name "$name" --timeout "$timeout" -- "$@"; }

run_one() {
  case "$1" in
    secrets)        rc secrets 300 python3 scripts/ci/secrets_scan.py --base "$BASE_SHA" ;;
    new-deps)       rc new-deps 120 python3 scripts/ci/check_new_dependencies.py --base "$BASE_SHA" ;;
    workflow-pins)  rc workflow-pins 60 python3 scripts/ci/check_workflow_pins.py ;;
    escape-hatches) rc escape-hatches 120 python3 scripts/ci/escape_hatch_audit.py --base "$BASE_SHA" ;;
    placeholders)   rc placeholders 60 python3 scripts/ci/check_placeholders.py ;;
    gate-selftest)  rc gate-selftest 300 python3 -m unittest discover -s scripts/ci/tests ;;
    *) echo "gate.sh: unknown check '$1'" >&2; return 2 ;;
  esac
}

expand() {
  case "$1" in
    supply)   echo secrets new-deps workflow-pins ;;
    sast)     echo escape-hatches placeholders ;;
    selftest) echo gate-selftest ;;
    all)      echo supply sast selftest ;;
  esac
}

resolve() {
  local x
  for x in "$@"; do
    case "$x" in
      supply|sast|selftest|all) resolve $(expand "$x") ;;
      *) echo "$x" ;;
    esac
  done
}

failed=()
for check in $(resolve "${@:-all}"); do
  run_one "$check" || failed+=("$check")
done
if ((${#failed[@]})); then
  echo "[gate] FAILED: ${failed[*]}" >&2
  exit 1
fi
echo "[gate] all requested checks passed"
