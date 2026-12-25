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
| `tools/ci_watch/` | Read-only page showing each worktree's gate run (not part of the package) |

## Setup and checks

```bash
uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e '.[dev,reader]'
scripts/check.sh
scripts/check.sh --slow
scripts/check.sh --e2e
```

`scripts/check.sh` also writes `tmp/gate/` in the checkout it runs in (gitignored): `run.json`, the previous run as
`last.json`, and one log per step. `tools/ci_watch/` reads them to show every worktree's gate on one page.

Playwright uses system Google Chrome for browser checks. For a browser change, run
`.venv/bin/python scripts/demo_shot.py <scene> --out <phase screenshot directory>`. Open the two desktop
PNGs and the 390 px phone PNG to check the theme, layout and clipping before hand-back.

Run a focused check with `.venv/bin/pytest -q tests/<file>`. The default gate runs
`.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`, a `collect` step
(`.venv/bin/pytest -q --collect-only`, which fails in seconds when two test files share a basename) and
`.venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m "not e2e and not hardware and not slow"`.
`GATE_WORKERS` sets the xdist worker count (default 2). Seven bounded-memory and cost checks are marked `slow`; the
`--slow` flag adds `.venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m "slow and not hardware"` after unit.
The `--e2e` flag adds `.venv/bin/pytest -q -n "${GATE_WORKERS:-2}" -m e2e`.

GitHub Actions (`.github/workflows/ci.yml`) runs the same checks on every pull request, whatever its base branch,
and on every push to `main`: lint and collect, unit (`-n 4`), slow, and e2e in four shards (`E2E_SHARD=k/4`, whole
files per shard, set in `tests/e2e/conftest.py`). Its setup installs Codec 2, LAME and the fonts `web/styles.css` asks for first (Ubuntu Sans Mono, Adwaita Sans) from
apt, and fails if Codec 2, LAME, `c2enc`, `c2dec` or `node` are missing, so their tests never skip there. Run one shard locally with
`E2E_SHARD=2/4 .venv/bin/pytest -q -n 2 -m e2e`.
Every test has a 300 s limit (`pytest-timeout`, thread method, in `pyproject.toml`): a hung test fails with every
thread's stack. In CI each pytest step has its own limit under the job's, prints `--durations=20` (e2e runs `-v`), and
a failed or cancelled job dumps load, memory, the process tree and `dmesg` (`.github/actions/diagnose`).

The demo recorder loops its IQ file. A test that counts key-ups from a fixture records with
`record_and_show(..., max_s=N)` so the recorder stops on a sample count, not when a late stop request lands
(uv5r-131941 is 13.9 s, m17-155000 5.1 s). No retries: a flaky test gets its race removed.

Use branches named `feat/<phase-or-topic>-<slug>` or `fix/<slug>`. Write conventional commits.
Stage each build checkpoint by file and run its focused checks before committing. Use `gh` for PRs.

## Rules for every phase

- **Receive only.** Nothing opens a transmitter. The only external commands are the recorder, the fixed argv
  `git rev-parse --short HEAD` in `version.py` to read the build SHA, from the actions phase on a project's
  allow-listed argv lists, and the owner's voice decoders: one argv list per mode (dmr, p25, nxdn, dpmr) from the
  workbench config, never a project file or HTTP. `version.py` ignores failures. Never `shell=True`, never a command
  string from HTTP.
- **Token everywhere.** In `auth` `token` (the default), every HTTP and WebSocket request needs the token cookie or
  `Authorization: Bearer <token>`, localhost included. `cloudflare` and `off` are the owner's explicit choice and
  change only how a request to `public_url` proves itself (a Cloudflare Access JWT, or nothing); loopback and LAN
  requests always need the token. No new endpoint is exempt in any mode.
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
