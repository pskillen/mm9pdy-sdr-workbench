#!/usr/bin/env bash
# Lint, then the unit tests; with --e2e also the browser tests. Tests run in parallel with pytest-xdist.
# WORKBENCH_TEST_JOBS=<n> sets the worker count for both suites; 0 or 1 runs them serially (for debugging).
# Unset: units use `-n auto` (one per core), e2e uses 8 (each worker drives its own Chrome and server).
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

jobs="${WORKBENCH_TEST_JOBS:-}"
if [[ -n "$jobs" && ! "$jobs" =~ ^[0-9]+$ ]]; then
    echo "WORKBENCH_TEST_JOBS must be a whole number (0 or 1 = serial), got: $jobs" >&2
    exit 2
fi
if [[ "$jobs" == 0 || "$jobs" == 1 ]]; then
    unit_jobs=(-p no:xdist)
    e2e_jobs=(-p no:xdist)
else
    unit_jobs=(-n "${jobs:-auto}")
    e2e_jobs=(-n "${jobs:-8}")
fi

.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q "${unit_jobs[@]}" -m "not e2e and not hardware"

if [[ "${1:-}" == --e2e ]]; then
    .venv/bin/pytest -q "${e2e_jobs[@]}" -m e2e
fi
