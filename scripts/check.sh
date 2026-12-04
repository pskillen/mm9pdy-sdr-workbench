#!/usr/bin/env bash
# The local gate. Each run also writes tmp/gate/ in the checkout it runs in (gitignored): run.json (start, branch,
# HEAD, pid, args; finish, exit code and per-step result and duration), last.json (the run before) and one log per
# step. tools/ci_watch reads them; the terminal output is the same as without them.
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

# Parse the flags before touching tmp/gate, so a bad flag leaves the last run's record and logs alone.
usage() {
    echo "usage: scripts/check.sh [--e2e] [--slow]" >&2
}

RUN_E2E=0
RUN_SLOW=0
for arg in "$@"; do
    case "$arg" in
        --e2e) RUN_E2E=1 ;;
        --slow) RUN_SLOW=1 ;;
        -h | --help) usage; exit 0 ;;
        *) usage; exit 2 ;;
    esac
done

GATE_DIR=tmp/gate
mkdir -p "$GATE_DIR"
if [[ -f $GATE_DIR/run.json ]]; then
    mv -f "$GATE_DIR/run.json" "$GATE_DIR/last.json"
fi
rm -f "$GATE_DIR"/*.log

json_str() { printf '%s' "$1" | tr -d '[:cntrl:]' | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

GATE_START=$(date +%s)
GATE_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?")
GATE_HEAD=$(git rev-parse HEAD 2>/dev/null || echo "?")
GATE_ARGS="$*"
GATE_STEPS=()   # one JSON object per finished step
GATE_CURRENT="" # the step in progress
GATE_CURRENT_START=0

write_run() { # write_run <finished epoch or null> <exit code or null>
    local steps="" s
    for s in "${GATE_STEPS[@]+"${GATE_STEPS[@]}"}"; do steps+="${steps:+,}$s"; done
    if [[ -n $GATE_CURRENT ]]; then
        steps+="${steps:+,}{\"name\":\"$GATE_CURRENT\",\"state\":\"running\",\"started\":$GATE_CURRENT_START}"
    fi
    printf '{"version":1,"started":%s,"branch":"%s","head":"%s","pid":%s,"args":"%s","finished":%s,"exit":%s,"steps":[%s]}\n' \
        "$GATE_START" "$(json_str "$GATE_BRANCH")" "$(json_str "$GATE_HEAD")" "$$" "$(json_str "$GATE_ARGS")" "$1" "$2" "$steps" \
        >"$GATE_DIR/run.json.tmp"
    mv -f "$GATE_DIR/run.json.tmp" "$GATE_DIR/run.json"
}

finish() {
    local rc=$?
    if [[ -n $GATE_CURRENT ]]; then # a step was cut short (killed)
        GATE_STEPS+=("{\"name\":\"$GATE_CURRENT\",\"state\":\"failed\",\"started\":$GATE_CURRENT_START,\"seconds\":$(($(date +%s) - GATE_CURRENT_START)),\"exit\":$rc}")
        GATE_CURRENT=""
    fi
    write_run "$(date +%s)" "$rc" || true
}
trap finish EXIT

if [[ -t 1 ]]; then # keep the colours although the output now goes through tee
    export PYTEST_ADDOPTS="--color=yes ${PYTEST_ADDOPTS:-}"
    export CLICOLOR_FORCE=1
fi

write_run null null

# step <name> <command...>: run it, tee its output to tmp/gate/<name>.log, record the result.
step() {
    local name=$1 rc
    shift
    GATE_CURRENT=$name
    GATE_CURRENT_START=$(date +%s)
    write_run null null
    set +e
    "$@" 2>&1 | tee "$GATE_DIR/$name.log"
    rc=${PIPESTATUS[0]}
    set -e
    local secs=$(($(date +%s) - GATE_CURRENT_START)) state=passed
    ((rc == 0)) || state=failed
    GATE_STEPS+=("{\"name\":\"$name\",\"state\":\"$state\",\"started\":$GATE_CURRENT_START,\"seconds\":$secs,\"exit\":$rc}")
    GATE_CURRENT=""
    write_run null null
    return "$rc"
}

step ruff-check .venv/bin/ruff check .
step ruff-format .venv/bin/ruff format --check .
# Load every test file without running any: two test files with one basename stop pytest ("import file mismatch")
# in seconds here instead of partway through a long run.
step collect .venv/bin/pytest -q --collect-only -p no:xdist
step unit .venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m "not e2e and not hardware and not slow"

if ((RUN_SLOW)); then
    step slow .venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m "slow and not hardware"
fi

if ((RUN_E2E)); then
    step e2e .venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m e2e
fi
