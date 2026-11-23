# Plug-ins: a project's own analysers

**Status:** In progress

A project can carry its own analysers (`analysers/<name>.py` and `.md`). Each runs during analysis in its own process,
through a small public SDK that hands it the key-up's IQ and demodulated audio, the built-ins' values and the
context. What it returns is checked, stored in the analysis revision beside the built-ins' results and marked stale
when its file or `VERSION` changes. `sdr-workbench selftest` runs every analyser's own test on synthetic IQ with no
dongle.

| Page | Says |
| --- | --- |
| [Analyser contract](../../reference/analyser-contract.md) | The file, the inputs, the outputs, the limits, statuses and stale rules |
| [Writing an analyser](../../guide/writing-an-analyser.md) | The short path, for an agent or a person |
| [Cards](cards.md) | How a result looks in the Inspector: the card, statuses, lanes, Re-run and the stale badge |
| [Isolation](isolation.md) | What the process is given, what it is stopped by, and what the parent never trusts |

## Where the code is

| Path | What |
| --- | --- |
| `src/workbench/sdk/` | `__init__` (`verdict`, `smooth_mean`, `synthetic`), `types` (`Keyup`, `Capture`, `Context`), `harness` (the child), `selftest` (one test file), `synthetic` |
| `src/workbench/analysis/plugins.py` | The parent: read a block, run it with limits, check and store its results, stale, self-test runner |
| `src/workbench/analysis/plugin_result.py` | The output check (values, series, table, verdict, images, density) and its limits |
| `src/workbench/analysis/worker.py` | Runs the project's analysers after the built-ins; `--only <name>`; `summary.json` `plugins` |
| `src/workbench/server/routes_results.py` | Plug-in results in `keyups/{n}`, `plugins`, `plugins/{name}` and plug-in images |
| `src/workbench/cli.py` | `sdr-workbench selftest` |
| `web/views/analyser-card.js` | The result card, shared with the built-ins (see [cards](cards.md)) |

## What is stored

```
analysis/rev-N/
  summary.json                 "plugins": {name: {status, version, scope, ok, errors, timeouts, lanes, stale, error?}}
  plugins/<name>.json          {"keyups": {n: light result}} or {"capture": light result}
  plugins/<name>/k03.json      the whole result of key-up 3 (series, table, density); capture.json for capture scope
  plugins/<name>/k03/<file>    its images
  logs/<name>.log              the analyser's stdout and stderr (the newest 256 KB)
```

The light result has no series, table or density and names the whole file in `series_file`, the way `fsk4` does, so
the shared file stays small however many key-ups there are. `--only <name>` carries the other analysers' folders, files
and logs forward.

## Behaviour worth knowing

- A key-up that raises, times out or breaks a limit is that key-up's `error` or `timeout`; the others, the other
  analysers and every built-in result are unaffected. A plug-in that dies mid-run keeps the key-ups it finished.
- `error` in the revision's count: each non-ok plug-in result adds one to `summary.json` `errors`.
- A provisional (Analyse now, mid-run) revision does not run the analysers; it carries the last results over.
- Results are checked when the worker stores them and again in the worker (the child's `out.json` is not trusted).
- Options, timeout and references come from the run's project snapshot; the code that runs is the file in the project
  folder when the analysis runs.
- The export's `results.json` lists each plug-in's values, status and verdict beside the built-ins; `keyups.csv` has a
  `<analyser>_<value>` column for each scalar value a plug-in gave (see the [export reference](../../reference/export.md)).
- Project files can be named as reference inputs (`analysers.<name>.references`), path-checked, hashed into the
  stale check. A bit error rate against a known transmitted vector is a project's own analyser built on this; none ships.

## Known gaps

- A card draws each x-y series on its own plot; two series cannot be overlaid yet (see [cards](cards.md)).
- Network access is not blocked, and a plug-in can read or write anything the owner's user can. There is no process
  count limit (`RLIMIT_NPROC`), and no per-key-up time limit inside the job's timeout.
- Options and timeouts come from the run's snapshot: editing `project.json` does not change a re-analysis of an old
  run.
- A project cannot name its own interpreter.
- The Python test helpers (`check(keyup, run)`) are a later change.
