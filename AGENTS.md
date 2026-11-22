# SDR Workbench

The MM9PDY SDR Workbench is a receive-only RF test bench for narrowband radio signals.
It runs on the owner's computer and serves a desktop browser or a phone on the local network.

## Layout

| Path | Purpose |
| --- | --- |
| `src/workbench/` | Python package, CLI and FastAPI server |
| `web/` | Browser UI |
| `tests/` | Automated checks |
| `docs/` | Feature, reference and user documentation |
| `scripts/` | Developer checks and demo tooling |

## Setup and checks

```bash
uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e '.[dev]'
scripts/check.sh
scripts/check.sh --e2e
```

Playwright uses system Google Chrome for browser checks. For a browser change, run
`.venv/bin/python scripts/demo_shot.py <scene> --out <phase screenshot directory>`. Open the two desktop
PNGs and the 390 px phone PNG to check the theme, layout and clipping before hand-back.

Run a focused check with `.venv/bin/pytest -q tests/<file>`. The default gate runs
`.venv/bin/ruff check .`, `.venv/bin/ruff format --check .` and
`.venv/bin/pytest -q -m "not e2e and not hardware"`. The `--e2e` flag adds
`.venv/bin/pytest -q -m e2e`.

The gate runs tests in parallel with pytest-xdist: units with `-n auto` (one worker per core), e2e with `-n 8`.
Set `WORKBENCH_TEST_JOBS=<n>` to use `n` workers for both suites. `WORKBENCH_TEST_JOBS=0` or `1` runs serially,
which is what to use when debugging an ordering or timing problem. Tests must stay parallel-safe: a temporary
data dir and port 0 per server, nothing shared between tests except read-only inputs such as `WORKBENCH_DEMO_IQ`.

Use branches named `feat/<phase-or-topic>-<slug>` or `fix/<slug>`. Write conventional commits.
Stage each build checkpoint by file and run its focused checks before committing. Use `gh` for PRs.

## Rules for every phase

- **Receive only.** Nothing opens a transmitter. The only external commands are the recorder, the fixed argv
  `git rev-parse --short HEAD` in `version.py` to read the build SHA, and, from the actions phase on, a project's
  allow-listed argv lists. `version.py` ignores failures. Never `shell=True`, never a command string from HTTP.
- **Token everywhere.** Every HTTP and WebSocket request needs the token cookie or `Authorization: Bearer <token>`,
  localhost included. No new endpoint is exempt.
- **Every served path is checked** with `workbench.store.paths.inside()` (resolve, must stay under its root).
- **Results stay put.** Results are immutable per analysis revision; the socket never carries result bodies; live
  signals are never read by result components; lists append by stable id.
- **Never touch the owner's live setup.** Tests and demos use a temporary data dir (`--data "$(mktemp -d)"`) and a
  free port (port 0 or a random high port), never `~/.local/share/sdr-workbench` and never port 8766. Do not open the
  real dongle; the owner may be using it. Hardware tests are marked `hardware` and run only with `WORKBENCH_HARDWARE=1`.
- Plain words in every message the page shows ("Dongle busy: another program has it open"), never a raw traceback
  outside an error card.

## Docs

- Maintain one hub in `docs/features/<topic>/README.md` per feature. Give it one `**Status:**` line
  (`In progress` or `Done`) and add its row to `docs/features/README.md` in the same PR.
- Put deep dives in `docs/features/<topic>/<concern>.md` and formats in `docs/reference/`.
  Describe current behaviour. Put unfinished work under **Known gaps**. Keep issue and PR numbers out of feature hubs.
- Update `README.md` and relevant `docs/guide/` pages when users can do something new. Ship the docs with the change.
- Keep links to `tmp/` out of committed docs. Quote the relevant text when needed.
