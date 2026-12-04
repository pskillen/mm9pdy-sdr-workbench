# ci_watch: progress page for the local gate

This repo has no hosted CI: the gate is `scripts/check.sh [--e2e]`, run by people and agents in the main checkout and in
git worktrees under `.claude/worktrees/`, often several at once, each taking 10 to 20 minutes or more. ci_watch is a
small read-only page that shows, from a phone, how they are doing:

- one card per checkout (the main checkout, every worktree): branch, HEAD and its subject, and the open PR for the
  branch when `gh` can list it;
- its gate state: **running** (current step, elapsed, percentage and an ETA, pass, fail, skip and error counts so far,
  steps with their times), **passed** or **failed** (when, how long, the failing tests with their assertion line, or
  the last lines of a failed ruff step), **stopped** (the script died without writing its end), or **never run**;
- **runs that are not instrumented**: a `check.sh` or `pytest` process found through `/proc` is listed under the
  worktree it runs in, with its elapsed time and `-m` marker set but no progress. Branches cut before `check.sh`
  logged itself look like this;
- `sdr-gate*` jobs from `jobq status --json`, when jobq is installed (hidden when it is not);
- the last 15 finished runs across checkouts;
- the machine's free memory, load and swap (gates have run it out of memory before).

Stdlib Python only. The page refreshes every 10 s and works at 390 px width and in dark mode.

## What `check.sh` writes

Each run of `scripts/check.sh` writes `tmp/gate/` in the checkout it runs in (gitignored):

| File | Holds |
|---|---|
| `run.json` | start time, branch, HEAD, pid, args; at the end the finish time, exit code and each step's result and seconds |
| `last.json` | the previous `run.json`, so its step times give the ETA |
| `ruff-check.log`, `ruff-format.log`, `collect.log`, `unit.log`, `slow.log`, `e2e.log` | each step's output, tee'd (the terminal sees the same) |

The ETA for a pytest step comes from the `[ NN%]` markers in its log once past 5 %. Failing that, a step's expected time
is the first of these that has one (only **passed** steps of **finished** runs count, so a killed run's cut-short step
never does):

1. the step's time in this checkout's `last.json`;
2. the newest run in any checkout where that step passed, even if a later step failed;
3. the newest passing time the monitor has seen since it started (a removed worktree's times still count);
4. the newest passing time in its **state file**, which survives a restart and the removal of every worktree;
5. last, a rougher guess for the whole run: the wall time of the newest passed `scripts/check.sh` job (with or without
   `--e2e`, as the run has) labelled `sdr-gate*` in `jobq history --json`, minus the elapsed time (at least a minute).
   The page and the text output then say "rough". It is used only when a long step has no time from 1 to 4.

Steps still to come add their expected time. A ruff step with no earlier time makes it a "partial estimate". A `unit` or
`e2e` step with no percentage and no expected time at all makes the ETA unknown: the page shows `? %` and names the
step, rather than counting it as zero and reading 100 %.

## The state file

The monitor keeps one small file of its own, `step-times.json` (`{"steps": {"e2e": {"finished": <epoch>, "seconds":
<s>}}}`), in `$XDG_STATE_HOME/sdr-ci-watch/` (else `~/.local/state/sdr-ci-watch/`). Override the path with
`--state-file` or `$CI_WATCH_STATE` (tests and dev copies should). It is written atomically (temp file and rename) when a
newer passing time shows up. If it cannot be written, the error is logged and shown on the page, and the monitor carries
on with times in memory. A damaged file is ignored. It is the monitor's own state: it never touches a checkout or a job.

## Run it

```bash
python3 -I tools/ci_watch/ci_watch.py                    # text summary
python3 -I tools/ci_watch/ci_watch.py json               # the data behind the page
python3 -I tools/ci_watch/ci_watch.py serve --port 8707  # a dev copy on http://127.0.0.1:8707/
```

`--repo` names the main checkout (default: found from where the script sits, also inside a worktree). Tests:
`python3 -I tools/ci_watch/test_ci_watch.py` (log parsing, stored times, state, `/proc` matching, and `check.sh` against fake
`ruff`/`pytest`; pytest collects it too).

## What it reads

| Source | For |
|---|---|
| `<checkout>/tmp/gate/*` | the gate's state, steps, counts, failures |
| `git rev-parse`, `git log -1`, `git worktree list --porcelain` | branch, HEAD, extra worktrees |
| `/proc/<pid>/{cmdline,cwd,stat}` | uninstrumented `check.sh` and `pytest` runs |
| `/proc/meminfo`, `/proc/loadavg` | the headroom line |
| `jobq status --json`, `jobq history --json` | `sdr-gate*` jobs; whole-run times for the last-resort ETA |
| `step-times.json` (state file) | step times that outlive worktrees and restarts |
| `gh pr list --json number,headRefName,title,url` | PR links; cached 5 minutes, a failure hides them |

It never starts, kills or changes a gate, never signals a process and never fetches. Its only write is the state file above.

## Under a path prefix

Every URL the page uses is relative (`status.json`), so it works behind a proxy that strips a prefix. On the workbench
gateway it is published at `/ci/sdr/` by the user unit `workbench-ci-sdr.service` (port 9707), run from a copy of these
files under `~/workbench/ci-sdr`. Dev copies use a port outside 970x (8707 by default), so they are never published.
