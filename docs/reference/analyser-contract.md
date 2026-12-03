# Analyser contract

What a project's own analyser (`analysers/<name>.py` with its sidecar `analysers/<name>.md`) is handed, what it may
return, and the limits it runs under. The workbench imports nothing from a project: each analyser runs in a child
process of the analysis worker. For the isolation model see [plug-in isolation](../features/plugins/isolation.md); for
a first analyser see [writing an analyser](../guide/writing-an-analyser.md). The result shape the page and the export
read is in [analyser result](analyser-result.md).

## The file

```python
"""One line on what it measures."""

from workbench.sdk import verdict

VERSION = "1.0.0"  # required, a short string; bump it when the behaviour changes
SCOPE = "keyup"  # "keyup" (default) or "capture"
NEEDS = ["audio"]  # default ["iq"]; any of "iq", "audio"
LANES = ["level"]  # optional: series names that get a lane of their own on the Inspector's time axis


def analyse(keyup, ctx):  # SCOPE = "capture": analyse(capture, ctx)
    return {"values": {"x": 1.0}, "verdict": verdict("pass", "fine")}
```

The file needs a sidecar `analysers/<name>.md` (what it measures and what it returns). The name is the file name:
lowercase letters, digits and `_`, starting with a letter, and never a built-in name (`detector`, `levels`, `spectra`,
`audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`). Files starting with `_` and
`*_test.py` are not analysers. Nothing in `analysers/` is imported by anything but the analyser's own process:
**import only the standard library, numpy, scipy and `workbench.sdk`**.
Anything else is "missing module x". An analyser that needs its own environment is a results-writing action, not an
analyser.

## What `analyse` receives

All of it lives in `workbench.sdk` (`Keyup`, `Capture`, `Context`); the docstrings there are the contract.

| Input | Notes |
| --- | --- |
| `keyup.n`, `t0`, `t1` | The key-up's number (as the page shows it) and its start and end on the capture clock, seconds |
| `keyup.tags`, `step`, `marker`, `input` | Empty (`{}`, `None`) until timelines exist; `marker` is the last marker pressed before the key-up |
| `keyup.values` | The built-ins' values for this key-up: `{"levels": {...}, "fsk2": {...}, "fsk4": {...}}` (only those that gave an ok result; `fsk4` is absent when its gate turned the key-up away) |
| `keyup.iq` | complex64 at the capture's full sample rate with the channel shifted to DC: the key-up plus 200 ms either side (clipped at the capture's ends and at recorder gaps). Needs `"iq"` in `NEEDS`. Built on first use from a `np.memmap` slice of `iq.u8`, never the whole file. A key-up over 8 M samples (about 33 s at 240 kS/s) raises `SdkError`: stream it with `iq_chunks` |
| `keyup.core` | `(start, stop)` indices into `keyup.iq` of the detected span (context excluded) |
| `keyup.iq_u8` | The same span as a read-only `np.memmap` of the raw interleaved uint8 I, Q (centre 127.5, channel not shifted) |
| `keyup.iq_chunks(seconds)` | A generator of complex64 chunks of the span (at most 4 M samples each), channel at DC, phase continuous |
| `keyup.audio` | float32 instantaneous frequency in hertz at 48 kHz: the span through a 15 kHz low-pass and `resample_poly`, then the phase step between samples. This is the discriminator signal. The built-in AM and SSB analysers measure the complex baseband. Needs `"audio"` in `NEEDS`. The channel's own offset is not removed (see `keyup.values["levels"]["offset_hz"]`). Do not remove the **median** from a 4-level FSK key-up: the median of four levels sits anywhere between the two inner levels (369 Hz off on the lab burst), and a gain fitted after that reads about 2 % low. Remove the mean of the fitted levels, or fit the offset with the gain |
| `keyup.audio_core` | `(start, stop)` indices into `keyup.audio` of the detected span |
| `ctx.sample_rate`, `ctx.audio_rate` | The capture's rate; 48000 |
| `ctx.channel_hz`, `ctx.bandwidth_hz`, `ctx.offset_hz` | The run's frequency; the channel width (the project's `bandwidth_hz`, 12 500 by default; it will follow a `bandwidth` tag when timelines exist); the dongle's tuning offset |
| `ctx.options` | `analysers.<name>.options` from the run's project snapshot |
| `ctx.reference(name)` | A project file named under `analysers.<name>.references` (see below), as a checked `Path` |
| `ctx.run_dir`, `ctx.project_dir`, `ctx.out_dir` | Paths. `out_dir` is a fresh directory for this key-up: write images there. The analyser runs as the owner's user, so `run_dir` and `project_dir` are readable (and writable): by convention it only reads them |

A key-up's arrays are dropped when the next key-up starts. The process also has an address-space limit (below), so
stream anything long.

`SCOPE = "capture"`: `analyse(capture, ctx)` is called once. `capture.keyups` is the list of detected key-ups
(`{n, t0, t1, length_s, after_gap, near_gap, tags, step, marker, input, values, ...}`), `capture.iq_path` the capture
file (interleaved uint8 I, Q), `capture.total_samples`, `capture.values` the detector's values,
`capture.iq_slice(start, stop)` (at most 8 M samples) and `capture.iq_chunks(seconds)` to read it. Nothing is loaded for
you.

### SDK helpers

- `verdict(status, reason, refs=None)`: a verdict. `status` is `pass`, `warn`, `fail` or `unrated` (use that when the
  analyser could not judge, for example no frame was found).
- `smooth_mean(x, n)`: centred moving average, same length, float64. **Accumulate in float64.** A float32 running
  sum (`np.cumsum` of a float32 array) over millions of samples silently loses its low digits and a moving average
  built on it drifts. `np.cumsum(x, dtype=np.float64)` is the safe form.
- `synthetic`: the synthetic IQ builders (`noise`, `tone_burst`, `dead_carrier`, `fsk_burst`, `fsk_frame(profile, length,
  seq, bitrate, ...)` from a decode profile, `fsk4_burst`, `fm_voice`, `am_voice` for full-carrier AM,
  `ssb_voice` for USB or LSB, `p25_frames` and `p25_voice` for spec-built P25 calls, `nxdn_frames` and
  `nxdn_voice` for spec-built NXDN48 and NXDN96 calls, `m17_lab_capture`, `dmr_bursts` and `dmr_voice` for
  spec-correct DMR overs). Self-tests use `make_keyup(iq, ...)` to get `(keyup, ctx)` for the first key-up
  the workbench detects in the generated IQ.
  `make_keyup(iq, n=1, options=None, references=None, builtins=("levels", "fsk2"), builtin_options=None, ...)`:
  `builtins` names the built-in analysers whose values fill `keyup.values` (`levels`, `spectra`, `audio`, `fsk2`,
  `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`). A built-in with no result is left out.
  Selecting `dmr` or `m17` by name also measures a valid clock without sync. Naming `am` or `ssb` requests it
  explicitly, as in a named rerun. With `builtins="all"`, enabled AM and SSB project entries and options passed
  directly in `builtin_options` request explicit gating for those modes. Conditional values appear only
  when measurable. `references` is `{name: path}` for `ctx.reference`. Under `sdr-workbench selftest`,
  references default to the analyser's `analysers.<name>.references` and
  `ctx.project_dir` is the project folder, `ctx.options` is the analyser's `options` and the built-ins get the
  project's mode selections and options such as `levels` `silent_rms_hz`. What a test passes wins (`references` is merged over the
  project's); `builtins="all"` runs every built-in, and the list form is the full set, not an addition.

## What `analyse` returns

A dict, every key optional:

```python
{
    "values": {"preamble_bits": 128, "text": "short"},
    "units": {"preamble_bits": "bit"},
    "series": [
        {
            "name": "level",
            "unit": "dB",
            "t0": 1.2,
            "dt": 0.01,
            "y": [...],
            "zones": [{"lo": -3, "hi": 3, "label": "ok"}],
        },
        {"name": "response", "unit": "dB", "x": [...], "x_unit": "Hz", "y": [...]},
    ],
    "table": {"columns": ["bit", "error"], "rows": [[0, 1], [1, 0]]},
    "verdict": {"status": "pass", "reason": "preamble is 128 bits", "refs": ["preamble_bits"]},
    "notes": ["plain remarks"],
    "images": [{"file": "eye.png", "caption": "the eye"}],
    "density": [{"name": "eye", "x0": -1, "dx": 0.025, "y0": -3000, "dy": 62.5, "counts": [[0, 3], [1, 0]]}],
}
```

numpy scalars and arrays and tuples are converted. A key outside this list is an error.

| Part | Rule |
| --- | --- |
| `values` | Scalars only: a finite number, a boolean, null, or a string of at most 200 characters. A list, a dict or NaN is an error |
| `units` | name to text (at most 200 characters) |
| `series` | Time series `{name, unit, t0, dt, y}` (`dt` above 0) or x-y `{name, unit, x, x_unit, y}` (`x` as long as `y`, no nulls). At most **20,000 points** each. NaN and infinity in `y` become null. `zones` are `{lo, hi, label?}` |
| `table` | `{columns, rows}`; every row has one cell per column; cells are scalars as for `values` |
| `verdict` | `{status, reason, refs?}`; build it with `verdict()` |
| `notes` | Text, at most 500 characters each |
| `images` | At most **8**, each `{file, caption}`. `file` is a plain name (letters, digits, `.`, `_`, `-`) ending `.png` or `.svg`, a regular file the analyser wrote in `ctx.out_dir` (not a link), at most **2 MB**. A PNG must start with the PNG signature; an SVG must be an SVG and is refused if it holds a `script` or `foreignObject` element (prefixed or not), `javascript:`, `on...=` attributes or entity references. That check is defence in depth: the page's content policy allows no inline script. At most 2000 files and 64 MB in all may be left in the output folders |
| `density` | The same as a built-in's: at most 8 entries, each at most **256 by 256** cells, `dx` and `dy` above 0, equal-length rows of non-negative integers. Drawn on the analyser's card as a density plot (axes in your own units) |
| the whole result | At most **2 MB (2,097,152 bytes)** as JSON, images apart |

Anything over a limit makes that key-up's result `error` with the reason in plain words; the other key-ups carry on.

## Statuses

`ok`, `error`, `timeout` are stored. `stale` is worked out when a result is read (below) and is never a verdict.

- `error`: the analyser raised (the end of its traceback, its own lines only), exited, ran out of memory, was killed,
  returned something over a limit, or could not be started (missing module, no `VERSION`, a bad reference).
- `timeout`: it ran past `timeout_s`. Key-ups it finished before that keep their results.

A stored result is the built-in shape plus `source: "plugin"`, `rev` (the analysis revision), `profiles` (the run's
decode profiles), `references` (name to SHA-256 of each reference file) and `images[].path` (the image inside the
revision: `plugins/<name>/k<nn>/<file>`).

## Limits and isolation

One process per analyser per job: `python -I -m workbench.sdk.harness block.py in.json out.json`, started by the
worker, looping over the key-ups.

| What | Limit |
| --- | --- |
| Wall clock | `analysers.<name>.timeout_s` (1 to 600, default 60) for the whole job; then SIGTERM, SIGKILL 3 s later |
| Memory | `RLIMIT_AS` 2 GiB (`plugin_memory_bytes` in `config.json`, 64 MiB to 64 GiB) |
| CPU | `RLIMIT_CPU` = `timeout_s` + 5 s |
| Open files | `RLIMIT_NOFILE` 256 |
| File size | `RLIMIT_FSIZE` 64 MB |
| Environment | only `PATH`, `HOME` (the scratch directory), `LANG`, `PYTHONHASHSEED=0`, `OMP_NUM_THREADS=1` |
| Where | cwd is a scratch directory under the revision being built, deleted afterwards; stdout and stderr go to `logs/<name>.log` in the revision (the last 40 lines are shown with an error) |
| If the worker dies | the analyser is killed with it (`PR_SET_PDEATHSIG`); a child it started that left the process group is killed when the job ends |
| Error text | at most 4000 characters |
| Mid-run analysis | a provisional (Analyse now) revision does not run the project's analysers; it carries the last results over |

The network is not blocked. This is robustness, not a sandbox: an analyser is project code written by the owner's
agents and runs as the owner's user. No HTTP endpoint accepts code; an analyser is only ever a file in a registered
project folder.

The parent checks everything the child writes a second time and never trusts `out.json`.

## Reference files

An analyser that needs a project file (a lab table of the vector a radio transmitted, a known answer) declares it:

```json
"analysers": {"lab_ber": {"references": {"table": "data/lab-table.json"}, "timeout_s": 120}}
```

and reads it with `ctx.reference("table")`. Each path is relative to the project folder and is checked with the
workbench's usual path rule: it must stay inside the folder, with no symbolic link on the way, name a plain file and
be at most 64 MB. `validate` reports a bad one; at run time a bad one makes the analyser's results `error` before it
starts. The file's SHA-256 is stored with each result, so editing the table marks the results stale. A built-in
analyser takes no references. A bit error rate against a known transmitted table is this kind of analyser (a project's
own block); the workbench does not ship one.

In a self-test the same names work: `sdr-workbench selftest` hands the test process the project folder and the checked
reference paths, and `synthetic.make_keyup` puts them in `ctx` (`ctx.reference(name)`, `ctx.project_dir`), so a test
does not hard-code the folder layout. A reference that fails the check above fails the self-test with the reason.

## Stale results

Each stored result records `name`, `version`, `sha256` (of the file that ran), the decode profiles and the revision.
Reading a revision compares them with the analyser's file in the run's project folder as it is now:

| Case | Reason shown |
| --- | --- |
| `VERSION` differs | `VERSION changed from 1.0.0 to 1.1.0: re-run this analyser` |
| The file differs, `VERSION` does not | `file changed but VERSION was not bumped: re-run this analyser` |
| A reference file differs | `reference file table changed: re-run this analyser` |

An ok result then reads as status `stale` with the reason in `stale`; the stored result is not changed. An error
result keeps its status and gains the same `stale` text. Re-run one analyser with
`python -I -m workbench.analysis.worker <run> --rev N --only <name>` (the revision then carries every other result
forward) or all of them by analysing the run again. Options and timeouts come from the run's own project snapshot.

## Self-tests

`analysers/<name>_test.py` is a stdlib `unittest` file that `import`s its analyser and calls it on synthetic IQ
(`workbench.sdk.synthetic`). `sdr-workbench selftest <project folder or id> [--json]` runs each one in its own process
(`python -I -B -m workbench.sdk.selftest`, the same environment and limits, 120 s), prints PASS, FAIL, TIMEOUT or NO TEST
per analyser, exits 1 if any failed, and records `{status, ran_at, version, sha256, output_tail}` per analyser in
`<data>/selftest/<project id>.json`. `GET /api/projects/{id}` returns each analyser's last record as `selftest` with an
`outdated` flag.

## HTTP

Beside `GET .../revs/{rev}/keyups/{n}` (which now includes each analyser's whole result and is never cached when it
does), a revision serves `GET .../revs/{rev}/plugins` (each analyser's summary row and live `stale`),
`GET .../revs/{rev}/plugins/{name}` (all its results; `{"capture": ...}` for capture scope) and
`GET .../revs/{rev}/plugins/{name}/{part}/{file}` for an image (`part` is `k01` or `capture`; only `.png` and `.svg`,
type fixed, no sniffing). All need the token.
