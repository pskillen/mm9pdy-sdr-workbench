# Run folder

Each run lives under `<data>/runs/<project>/<id>/`. A free-run ID is `YYYYMMDD-HHMMSS-free` in UTC with a
four-digit hexadecimal suffix when the same second would create a duplicate. The directory and `results/` are
created before starting the recorder. A start that saves no samples is discarded.

| Entry | Purpose |
| --- | --- |
| `run.json` | Schema 1 metadata. Created by the server and updated atomically. |
| `iq.u8` | Unsigned 8-bit I and Q bytes interleaved in that order, two bytes per sample. Saved files become read-only (0444). |
| `rec.json` | The recorder child's latest counter snapshot. It may be absent before the first buffer or stale after a crash. |
| `rtl.log` | Recorder stderr. |
| `results/` | Directory reserved for later phases (timeline test results). |
| `actions/` | One `<step uid>.log` per check or action that ran (`actions/send#1.log`): its merged, redacted output (at most 20 MB). Written only when a step ran a command. |
| `analysis/rev-N/` | Immutable analysis revisions (the newest two); `run.json` `analysis.current_rev` names the current one. A revision holds the analyser JSON files, `clips/k<nn>.wav`, one WAV per key-up, `tests.json` (every vote and the computed run verdict), `table.json` (the results table), and, when the project has its own analysers, `plugins/` (their results and images) and `logs/<name>.log`, and, when an action wrote results, `external/<name>.json` (see [the results file](results-file.md)). See [analysis](../features/analysis/README.md). |
| `inputs/<step uid>/<field>/` | The photos of a `screen-log` field (`inputs/copy-log#1/log/`): `s01.jpg`, `s02.jpg` and so on (the whole camera frame, read-only, never renumbered), `draft.json` and, for photos that arrived after the step finished, `orphans/<client id>.jpg`. Written only when a step has photos. See [screen logs](../features/screen-logs/README.md). |
| `export/` | `results.json`, `keyups.csv`, `power_snr.csv` and `table.csv`, rewritten after every analysis revision. See [export](export.md). |

DMR and M17 keep light results in `dmr.json` and `m17.json`, with full results and decoded voice in the
mode folders. DMR frame records and their sidecar share `dmr/`. A historical combined revision keeps the Eye
result and decoded audio under `fsk4/` and any DMR frames under `dmr/`. See
[mode migration](../features/analysis/mode-migration.md) for playback and re-analysis behavior.

## run.json

| Field | Meaning |
| --- | --- |
| `schema`, `id`, `project`, `kind` | Schema number (1), directory ID, project ID (`default` unless a registered project was current) and run kind (`free`, or `timeline` for a run driven by a project's timeline). |
| `state` | `recording`, `stopped`, `interrupted` or `error`. |
| `started`, `stopped` | ISO 8601 UTC timestamps. `stopped` is null while the run is active. |
| `label`, `notes` | Optional run label (at most 200 characters) and notes (4000), defaulting to empty strings. The Runs list edits them with `PATCH /api/runs/{project}/{id}`. |
| `frequency_hz`, `tune_hz` | Requested channel frequency and actual tuned centre, in hertz. |
| `dongle` | Requested settings with `gain` in dB or `"auto"`, `digital_agc` as a boolean, `ppm`, `sample_rate` in samples/s and `offset_hz`. |
| `recorder` | `source` and `warnings` array. Updated after the child exits to reflect any fallback. New runs also store the recorder `pid` and process group `pgid` for recovery. |
| `workbench` | `version` and `git_sha` (null when unavailable). |
| `project_snapshot` | The project as it was when the run started: `{schema, path, builtin, content_hash, manifest, timelines, files}`, where `files` maps each block file's relative path to its SHA-256. The analysis worker reads decode profiles, options and the project folder from it. See [project format](project-format.md). |
| `firmware` | The manifest's `firmware` block (`{name, expects, commit?, note?}`) or null. |
| `project_hash` | The project's content hash (the SHA-256 over the sorted `files` map). |
| `marks` | Array of `{t, key, label, nonce}` objects. `t` is seconds from the first buffer. `key` may be null. The nonce deduplicates retries. |
| `error` | Plain-words terminal error or null. |
| `bytes`, `seconds`, `samples` | Final I/Q file size, duration calculated from file size and sample rate, and count of I/Q pairs. |
| `analysis` | Added by the first analysis: `{current_rev, revs[], provisional, upto_bytes, threshold_db}`. `current_rev` names the revision in `analysis/rev-N/`, `revs` lists the kept revisions with their creation time, and `upto_bytes` is set for a provisional (mid-run) revision. |
| `keyup_edits` | Optional saved manual spans and per-key-up analyser choices. See [saved key-up edits](#saved-key-up-edits). |
| `expected_samples`, `gaps`, `clip_frac` | Expected sample count and gaps from the last snapshot, and the total clipped byte count divided by the final size. |

A gap entry is `{at_s, missing_samples}`, giving its capture-clock time in seconds and missing I/Q pairs.
The run's final byte count comes from the file even when the last snapshot predates a crash.

## Saved key-up edits

`keyup_edits` has `version: 1`, `manual` (an array of `{id, span}` objects) and `choices` (an array of
`{identity, analyser}` objects). A span is `{segment, start, stop}`. `segment` is the zero-based recorder
segment index. `start` and `stop` are sample offsets in the compact IQ file, with `stop` excluded.
The bounds use that segment's 10 ms window grid.

A manual identity is `{kind: "manual", id}`. The ID stays the same when the span moves. A detected
identity is `{kind: "detected", span}`, anchored to the capture bounds when the choice was made.
The optional `detector` override stores `gap_ms`, `minimum_ms`, `threshold_db` and `whole_capture`.
The block is present while at least one manual span, choice or detector override is saved. A successful edit publishes
the block and new revision pointer in the same atomic `run.json` update.

New analysis history entries can carry `geometry` in `analysis.revs[]`: `sample_rate`, `segments` (pairs
of sample offsets), `offset_hz`, `floor` (linear noise floor) and `windows` (key-up number strings mapped
to sample spans). This lets a targeted pass recover the exact bounds of a key-up in its base revision.

## Revision summary

`analysis/rev-N/summary.json` holds the results list. New analyses include the effective `detector` settings.
Automatic detection also writes `hot.bin`, one packed bit per complete 10 ms window, most significant
bit first, with each recorder segment padded to a byte boundary. Its key-up rows can include these fields:

| Field | Meaning |
| --- | --- |
| `manual` | Persistent manual ID, when the row comes from a saved manual span. |
| `identity` | Resolved manual or detected identity for a manual row or a row with an applied choice. |
| `analyse_as` | `{identity, analyser}` for an applied choice. The identity keeps the saved anchor when the detected bounds shift. |

`keyup_notices` holds revision notices about overlaps or saved choices. When there are suppressed detections,
`suppressed_keyups` lists their `{t0, t1}` bounds in capture seconds to three decimal places. The corresponding
detected numbers are absent from the results list. The [export](export.md) carries the per-row edit fields.

## Timeline keys in run.json

A timeline run (`kind: "timeline"`, folder ID `YYYYMMDD-HHMMSS-<timeline id>`) adds these keys. The run engine writes
them as the run goes; the analysis worker reads them to bind each final key-up. See
[timelines](../features/timelines/README.md).

| Key | Meaning |
| --- | --- |
| `timeline_id`, `timeline` | The timeline's id, and `{id, name, frequency, recording}` with `recording` as `{from, to, stop_after_s, max_s}`. |
| `steps` | One entry per step instance: `{uid, step_id, attempt, block, status, t_start, t_end, wall_start, wall_end, reason?, expect?, timer_end?, advance_held?, action?, override?}`. `advance_held` is `owner` when the owner pressed **Hold** on a step that moves on by itself, or `over` when a key-up prompt heard more key-ups than expected; a key-up prompt with `auto_advance` also keeps `advance_at` (Unix seconds) or `advance_left` (seconds, while paused by a keyed radio); a timer at zero waiting for a keyed radio keeps
`advance_paused: true`. A check or action step has `action: {id, kind, status, argv, parts, cwd, env: [{name, set}], timeout_s, started, ended, exit, log, message, track_s, results?}` (`results` is `{name, path, error?}` for a [results action](results-file.md): where it writes its file; `status` is `waiting`, `blocked`, `running`, `ok`, `failed`, `timeout`, `stopped`, `error` or `aborted`; `started` and `ended` are Unix seconds; no secret value is ever in it; `shell` says the command is a shell given a string; `pgid` is there only while it runs; `interrupted` means the server stopped while it ran) and a check that was overridden has `override: {at, device, note}`. `uid` is `<step_id>#<attempt>`; `status` is `pending`, `active`, `done`, `skipped`, `failed`, `timeout`, `overridden` (an attempt ended by a redo, or a check the owner let pass: that one has `override`) or `aborted`. `t_start` / `t_end` are seconds on the capture clock, null before recording starts; `wall_*` are Unix seconds. A redo inserts attempt n+1 right after attempt n. |
| `tags_timeline` | `[{t, wall, tags, source}]`: the full tag set in force from `t` (null: from the start of the capture), and what set it (a step uid or `marker:<key>`). |
| `inputs` | `[{step_uid, bind, t, values, at, device}]`. `bind` is `keyup` (`t` is the midpoint of the key-up it belongs to, seconds) or `run` (`t` is null); `at` is ISO 8601 UTC. An entry for a `screen-log` field with photos also has `screens: {<field>: {shots: ["s01", ...], screen, readers: [...], edited_rows, plain}}`: which photos the submitted log came from, the preset, the readers used, how many rows the owner edited, and whether the text was typed as plain text. |
| `screen_drafts` | `[{step_uid, field, state, reason?, shots}]`: each screen-log draft that had photos, once closed. `state` is `submitted` or `abandoned`; `reason` says why (`skipped`, `redone`, the abort reason, `the workbench stopped`); `shots` lists the ids. Photos are never deleted by closing a draft. |
| `screen_orphans` | `[{step_uid, field, client_id, at, device}]`: photos that reached a step after it had finished, kept under `orphans/`. |
| `superseded` | `[{attempt_uid, t_from, t_to}]`: capture-clock spans of attempts a redo ended. A key-up that started inside one is superseded. |
| `restored` | Start times (`t0`) of superseded key-ups the owner put back. |
| `verdict` | `{aborted?, computed?, override?}`. `aborted` is the engine's (`<reason>` when the run was aborted); `computed` is the analysis lane's copy of the newest revision's computed verdict (`{status, source, reason, keyup, sources}`); `override` is the owner's (`{status: pass \| warn \| fail, note, at, device}`). Each writer touches only its own key. See [tests and verdicts](../features/tests-and-verdicts/README.md). |

Key-ups in `analysis/rev-N/summary.json` gain `tags`, `step` (the uid active when the key-up started), `marker`,
`superseded` (bool) and `input` (the typed values bound to it, `{}` when none). A free run's key-ups get empty tags,
no step, `superseded: false` and no input. A revision made after a results action finished also has `external`
(`{name: {status, step, scope, producer, verdict, error}}`, one per results action, `status: "did_not_run"` for one the
timeline uses that never finished) in `summary.json`, and a key-up row has `external` (`{name: values}`) when a results
file bound values to it by time.

### draft.json

`inputs/<step uid>/<field>/draft.json` is rewritten atomically after every change to a screen-log draft:
`{uid, field, screen, state, reason, rev, next_n, shots, edits, plain, plain_rev}`. `state` is `open`, `submitted` or
`abandoned`. `rev` rises on every change, a finished read included. A shot is `{id, n, client_id, at, device, frame:
[w, h], screen_box: [x, y, w, h], zoom, bytes, state, reader, error, rows}`: `state` is `reading`, `read`, `failed` or
`none` (no reader), `rows` are `{badge, text, doubt, cut}` as the reader gave them. `edits` maps a row number to the
owner's `{text, rev}`; `next_n` is the next shot number (an id is never reused in a draft).

An armed recorder writes `rec.json` with `state: "armed"` (and no samples) until the window opens.

## rec.json

| Field | Meaning |
| --- | --- |
| `state`, `source` | Child state (`armed`, `recording`, `stopped` or `error`) and actual source (`librtlsdr`, `rtl_sdr` or `demo`). |
| `samples`, `expected_samples` | I/Q pairs received and expected by the monotonic capture clock. |
| `first_buffer_unix`, `first_buffer_samples`, `elapsed_s` | Unix seconds when the first buffer arrived (null without samples), the I/Q pairs it held, and monotonic seconds since that arrival. Marker times add the first buffer's duration so they share the sample clock that key-ups use. |
| `clip_frac_1s`, `clip_samples` | Fraction of bytes clipped in the latest counter window and cumulative count of clipped bytes. |
| `gaps` | Array of `{at_s, missing_samples}` entries. |
| `digital_agc`, `error` | Whether the librtlsdr recorder requested digital AGC, and the child's plain-words error or null. |

The authenticated `GET /api/runs/current` combines the active or latest run's metadata with a nested
`rec` snapshot. It shows the in-memory terminal metadata while a failed final write is pending. The snapshot
is null until it exists, and the entire response is null when there is no run. It names the newest run of any
project; the page does not use it to decide what the Bench shows, which follows the run it saw recorded.
