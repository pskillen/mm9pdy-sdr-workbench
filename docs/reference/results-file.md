# The results file

For the revision summary and edit fields written by the workbench, see the
[run folder](run-folder.md#revision-summary) and [export](export.md).
For digital audio generated directly by the workbench, see [Revision playback files](#revision-playback-files).

A tool that cannot run as a plug-in (it needs its own Python, working folder or flags) is run as a project
[action](../features/actions/README.md) that **writes a results file** into the run's folder. When the action exits
0 the workbench reads the file, checks it, and shows it as a card badged **action** beside the analysers' cards. Its
values can be read by the project's tests, its own checks vote in the verdicts, and values for one key-up bind to it by
time. This page is what a tool's wrapper is written against; the machine-readable schema is
`src/workbench/schemas/results-1.json` and the repository's `docs/reference/examples/rx_chain.json` is a complete file.

Check a file before the owner sees it:

```
sdr-workbench validate --results docs/reference/examples/rx_chain.json
```

It prints every problem with its JSON path (`$.checks[1].status: must be one of pass, warn, fail, unrated`) and exits
1, or exits 0 for a good file. `--json` prints the same as JSON. It does not look at the files the results name: that
needs a run folder.

## Where it goes

The action names the file in the project:

```json
"rx-chain": {
  "kind": "action",
  "cwd": "{project_dir}",
  "argv": ["python3", "-E", "-s", "tools/rx_chain.py", "--workbench-results", "{run_dir}/results/rx_chain.json"],
  "results": {"name": "rx_chain", "path": "{run_dir}/results/rx_chain.json"}
}
```

- `name` is how tests read the values (`rx_chain.corner_hz`). Lower-case letters, digits and underscores, starting
  with a letter, and not the name of an analyser.
- `path` is filled in like an argument and must start with `{run_dir}/`. At pick-up it is resolved again inside the
  run's folder: a `..`, an absolute path elsewhere or a symbolic link out of the folder is an error, and nothing outside
  the run folder is read.

## The file

JSON, UTF-8, at most 2 MB, no `NaN` or `Infinity` (write `null`). `schema` and `producer` are required; everything
else is optional.

```json
{"schema": "sdr-workbench.results/1",
 "producer": {"name": "rx_chain", "version": "0.4.0"},
 "scope": "run",
 "values": {"delay_ms": 38.2, "corner_hz": 240, "order": 1, "misses": 1},
 "units": {"delay_ms": "ms", "corner_hz": "Hz"},
 "series": [{"name": "H(f)", "unit": "dB", "x_unit": "Hz", "x": [100, 200, 400], "y": [0.0, -0.2, -0.9]}],
 "checks": [{"id": "corner", "status": "pass", "reason": "240 Hz <= 300 Hz, order 1"},
            {"id": "misses", "status": "fail", "reason": "1 miss in rxa_halves.tsv"}],
 "verdict": {"status": "fail", "reason": "1 miss"},
 "keyups": [{"t": 12.4, "values": {"lsf_ok": true}}],
 "files": ["rx_chain/A1-80/hf.png"],
 "notes": []}
```

| Key | Meaning and limits |
| --- | --- |
| `schema` | Exactly `"sdr-workbench.results/1"`. |
| `producer` | `{name, version?}`: the tool, shown on the card. |
| `scope` | `"run"` (the default) or `"keyup"`. A run-scope file's `values` are about the whole run and every key-up can read them; a key-up-scope file gives values only through `keyups`. |
| `values` | Name to a number, a short string (at most 200 characters), `true`, `false` or `null`. At most 200 names. |
| `units` | Value name to a unit string. |
| `series` | At most 20. Each is `{name, unit?, x_unit?, x, y}` (an x-y curve: `x` and `y` of the same length, at most 20,000 points) or `{name, unit?, t0, dt, y}` (a time series). `null` in `y` is a gap. |
| `checks` | The tool's own verdicts, at most 50: `{id, status, reason?}` with `status` one of `pass`, `warn`, `fail`, `unrated`. `id` is letters, digits, `.`, `_` and `-`, and unique in the file. |
| `verdict` | The tool's overall verdict: `{status, reason?}`. |
| `keyups` | `{t, values}` entries, at most 500. `t` is seconds on the capture clock (the same clock key-up times use) and binds to the final key-up that covers that time, including a manual key-up. A time between key-ups, or inside one a Redo set aside, binds to nothing. Later entries win. |
| `files` | At most 20 paths under the run's folder. PNG and SVG pictures show on the card, other files are download links. A path outside the run's folder, a missing file, a link, a picture that is not a valid PNG or SVG of at most 2 MB (an SVG with script, an event handler or an entity is refused) and the workbench's own files (`run.json`, `iq.u8`, `rec.json`, `rtl.log`, `analysis/`, `actions/`, `export/`) and a file with other hard links (it may be a file outside the run) are left off, each with a note on the card. |
| `notes` | Plain-text lines, at most 50 of at most 500 characters. |

Any other key is an error, so a typo is caught.

## What the workbench does with it

When the action's step exits **0** the next analysis revision reads the file, checks it and copies it to
`analysis/rev-N/external/<name>.json`. That file has the analyser result's shape (`name`, `version`, `sha256`,
`scope`, `status`, `values`, `units`, `series`, `verdict`, `notes`) plus `source: "action"`, `producer`, `checks`,
`keyups`, `files` and `action` (the step, the argv that ran, the working folder, exit code, status and when it ran).

- **Tests.** A test reads `<name>.<value>`. Run-scope values are readable by every key-up's tests; a run-scope threshold
  test (`applies: {scope: "run"}`) judges the run once, from `<name>.<value>` and the run's typed input (`input.*`). A
  key-up value that was bound by time overrides the run-level one for that key-up.
- **Verdicts.** Every `checks` row and the `verdict` is one vote on the run, with the source
  `rx_chain (action, step rxchain)` (the results name, then the step id). They count like an analyser's votes: the
  worst wins (`pass < unrated < warn < fail`), and an `unrated` of theirs decides only when nothing else judged.
- **Revisions.** Revisions are immutable. Later revisions carry the record forward unchanged; Re-analyse never runs the
  action again and never reads the file again. **Redo** on the action's step runs it again, and the newer file wins in
  the next revision.

## When it goes wrong

The card shows `error` with the reason and the last lines of the command's output, and the run verdict counts it as an
analyser error. The tool gave no verdict, so the run is `unrated` (never a pass) until it is fixed, and tests that read the name are `unrated` too. A number beyond about 1e308 is an error (write a smaller one).

| What happened | The card says |
| --- | --- |
| Exit 0 and no file | `The command ran but wrote no results file at results/rx_chain.json` |
| A file over 2 MB | `The results file ... is N bytes; the limit is 2097152 (2 MB)` |
| Not JSON, or `NaN` | `The results file ... is not valid JSON: ...` or `NaN is not allowed in JSON; write null` |
| Does not match the schema | `The results file ... does not match the schema: $.checks[1].status must be one of ...` |
| The path leaves the run's folder | `The results path is outside the run's folder: a results file must be written inside it` |
| Non-zero exit, a timeout or a stop | `rx_chain exited with code 3`, `rx_chain timed out and was stopped`, `rx_chain was stopped before it finished` |

An action that never ran (skipped, or the run was aborted first) has no card, and a test that reads it says
`needs rx_chain.misses; rx_chain did not run` and is `unrated`. A run of a timeline that does not use the action
shows nothing about it.

## The card

An analyser-style card with an **action** badge: the tool's name and version, its verdict, the command that ran (one
chip per argument) with its exit code, the step and when it finished, the `checks` as rows with verdict chips, the
values, the series as plots, the pictures inline (click to open one larger) and the other files as downloads. It has no Re-run:
Redo the step during the run. Files are served by `GET /api/runs/{project}/{run}/files?path=&rev=`, which serves only a
path the revision's results named, only from inside the run's folder, pictures as images that can run nothing and
everything else as a download.

## Revision playback files

Digital analyser results and media live under `analysis/rev-N/<mode>/`, where `<mode>` is `dmr`, `m17`,
`nxdn` or `p25`. The full `kNN.json` holds the [voice map](analyser-result.md#digital-voice-timing).
The mode's shared results file only keeps the light key-up results.

| File in the mode folder | Contents |
| --- | --- |
| `kNN-voice.wav`, `kNN-voice.mp3` | Primary over's decoded audio, when available |
| `{n}.frames`, `{n}.json` | The primary DMR, P25, NXDN or dPMR over's frame file and description, when available |
| `transmissions/kNN/over-NN/` | Each available over's frames and timing description, or M17 stream description and slot timings |
| `kNN-listen.wav` | Capture-timed PCM with silence through gaps, when there is playable voice |

To read the listen WAV, use the authenticated `GET /api/runs/{project}/{id}/revs/{rev}/voice/{n}.wav` with both
`timeline=1` and the explicit `analyser` parameter. The existing WAV and MP3 URLs serve the primary audio.
