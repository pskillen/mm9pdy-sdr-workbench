#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q -m "not e2e and not hardware"

if [[ "${1:-}" == --e2e ]]; then
    .venv/bin/pytest -q -m e2e
fi
