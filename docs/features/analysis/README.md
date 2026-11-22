# Analysis

**Status:** In progress

An analysis worker reads a run's `iq.u8` in chunks, finds the key-ups and measures each one. It is a separate
process (`python -I -m workbench.analysis.worker <run_dir> --rev N`), so a long analysis cannot starve a recording
and a crash is a status, not a dead server. Memory stays bounded whatever the run length: the file is read through
a memory map, the baseband is never kept, and only small 10 ms and 20 ms series are held.

## Pipeline

1. **Stream.** `analysis/stream.py` splits the capture at the recorder's `rec.json` gaps into gap-free stretches and
   yields chunks of at most about 5 s (and 1 M samples), each with a little overlap so filter seams stay clean.
   The audio rate is exactly 48 kHz (`resample_poly`; 240 kS/s and 1.024 MS/s both work).
2. **Detect.** Power in 10 ms windows, a noise floor at the 20th percentile, runs of at least 50 ms joined across
   gaps under 60 ms. No key-up spans the cut the recorder reported for a gap, and key-ups after the first gap are
   marked `after_gap`. The recorder notices a gap up to a second late, so a key-up ending within a second before a
   cut is marked `near_gap`: its end may be discontinuous.
3. **Measure.** For each key-up the `levels` built-in demodulates just that key-up (plus 200 ms either side).

`--upto-bytes B` analyses only the first `B` bytes (a provisional revision, for "analyse now" during a recording)
and `--threshold-db` changes the 10 dB detection threshold. `--only NAME` runs one analyser (the detector always
runs, as it defines the key-ups) and carries the other analyser's file over from the current revision.
`--no-point` writes the revision but leaves `run.json` for the caller to update.

## Revisions

Every analysis writes `analysis/rev-<N>/` into a temporary directory and renames it into place, so a reader never
sees half a revision, and a killed worker leaves the previous revision current (leftover temporary directories are
removed by the next write). Then `run.json` gains `analysis: {current_rev, revs[], provisional, upto_bytes,
threshold_db}`. At most two revisions are kept; the older one is deleted only after the newer one is written and
pointed at. Revisions are immutable.

| File in `rev-N/` | Content |
| --- | --- |
| `summary.json` | `{rev, provisional, upto_bytes, keyups: [{n, t0, t1, length_s, after_gap, near_gap, values}], errors}` for lists |
| `detector.json` | One [analyser result](../../reference/analyser-result.md): floor, threshold, key-up table, `power`, `snr` and `clip_frac` series |
| `levels.json` | `{keyups: {"1": result, ...}}`, one analyser result per key-up number |
| `meta.json` | Revision number, provisional flag and byte limit |

An analyser that raises gets `status: "error"` and the end of its traceback; the others still run.

## Built-in analysers

| Analyser | Scope | Version | Reports |
| --- | --- | --- | --- |
| `detector` | capture | 1.1.0 | key-up times, noise floor, power, SNR and clipping series |
| `levels` | key-up | 1.1.0 | level, SNR, offset (centroid and median), peak and RMS deviation, `silent`, clip share, deviation and SNR series |

Definitions are in [levels.md](levels.md). `levels` casts no verdict: a dead-carrier pass or fail is a project's
threshold test.

## Fixtures

Two real UV-5R Mini and GD77 captures are committed under `tests/fixtures/iq/` (trimmed from longer recordings by
`make_fixtures.py`) with regression tests that pin the measured values. See [levels.md](levels.md#fixtures).

## The server and the page

The analysis lane (`server/analysis_lane.py`) runs one worker at a time, with at most one queued job per run. It
starts a full pass when a run stops, and **Analyse now** (or `POST /api/runs/current/analyse` with `{"now": true}`)
runs a provisional pass over the bytes written so far. The lane spawns the worker with `--no-point`, then records
the new revision in `run.json` itself and prunes old ones, so the server is the only `run.json` writer. A worker
crash becomes a `job` error and leaves the previous revision current.

The socket carries `job` progress (and a `jobs` state part) and `results {run, rev, keyups, provisional, changed}`
messages, never result bodies. The page fetches a revision once through `web/results-cache.js` (cached by
project, run and revision; frozen objects) and shows a "Results updated (rev N): Show" toast. Nothing on screen
changes until **Show**. A run recorded in this browser session never loads results by itself; a run opened later
shows its current revision on load.

| Route | Returns |
| --- | --- |
| `POST /api/runs/{project}/{id}/analyse` | 202; body `{now?, threshold_db?}`. `now` is for a run still recording |
| `GET /api/runs/{project}/{id}/revs/{rev}/summary` | `summary.json` |
| `GET .../revs/{rev}/keyups/{n}` | `{n, results: {levels: result}}` |
| `GET .../revs/{rev}/capture` | the detector's result and series |

`current` replaces `{project}/{id}` for the active or latest run. Revision responses are immutable
(`Cache-Control: private, max-age=31536000, immutable`) at their own `{project}/{id}` URL; the `current`
alias answers `no-store` because it names a different run over time.

After **Show** on a stopped run the desktop Bench switches to a review layout: the results list takes the left
column, the live column steps aside, and the band offers **Re-analyse** and **New run**.

## Known gaps

- Spectrograms, audio clips, FSK decoding and export are not part of this pass.
- Analysers are the two built-ins; project analysers and tests come later.
- The channel width for the offset centroid (12.5 kHz) and the silent threshold (10 Hz) are not yet project options.
- The noise floor is the 20th percentile of window power, so a key-up covering more than about 80 % of a capture
  finds nothing. Revisit with the threshold options.
- Gaps are located only to the second (see `near_gap`).
- The phone has no review layout: it keeps its tabs and shows the list on **Results**.
- A hung worker is stopped after three minutes without a progress line, and a worker orphaned by a killed
  server is killed when the next server starts, but analysers do not yet have a per-analyser time limit
  (`status: timeout` is not produced).
- `keyups/{n}` returns every analyser file in the revision that holds a `keyups` map, but only the built-ins exist.
- The Inspector panel (per-key-up plots from the revision API) is empty; the list shows summary values only.
- A mid-run revision is replaced, not appended to: each Show swaps the whole list.
