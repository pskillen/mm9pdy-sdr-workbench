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
| `analysis/rev-N/` | Immutable analysis revisions (the newest two); `run.json` `analysis.current_rev` names the current one. A revision holds the analyser JSON files, `clips/k<nn>.wav`, one WAV per key-up, and, when the project has its own analysers, `plugins/` (their results and images) and `logs/<name>.log`. See [analysis](../features/analysis/README.md). |
| `export/` | `results.json`, `keyups.csv` and `power_snr.csv`, rewritten after every analysis revision. See [export](export.md). |

## run.json

| Field | Meaning |
| --- | --- |
| `schema`, `id`, `project`, `kind` | Schema number (1), directory ID, project ID (`default` unless a registered project was current) and run kind (`free`). |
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
| `expected_samples`, `gaps`, `clip_frac` | Expected sample count and gaps from the last snapshot, and the total clipped byte count divided by the final size. |

A gap entry is `{at_s, missing_samples}`, giving its capture-clock time in seconds and missing I/Q pairs.
The run's final byte count comes from the file even when the last snapshot predates a crash.

## rec.json

| Field | Meaning |
| --- | --- |
| `state`, `source` | Child state (`recording`, `stopped` or `error`) and actual source (`librtlsdr`, `rtl_sdr` or `demo`). |
| `samples`, `expected_samples` | I/Q pairs received and expected by the monotonic capture clock. |
| `first_buffer_unix`, `first_buffer_samples`, `elapsed_s` | Unix seconds when the first buffer arrived (null without samples), the I/Q pairs it held, and monotonic seconds since that arrival. Marker times add the first buffer's duration so they share the sample clock that key-ups use. |
| `clip_frac_1s`, `clip_samples` | Fraction of bytes clipped in the latest counter window and cumulative count of clipped bytes. |
| `gaps` | Array of `{at_s, missing_samples}` entries. |
| `digital_agc`, `error` | Whether the librtlsdr recorder requested digital AGC, and the child's plain-words error or null. |

The authenticated `GET /api/runs/current` combines the active or latest run's metadata with a nested
`rec` snapshot. It shows the in-memory terminal metadata while a failed final write is pending. The snapshot
is null until it exists, and the entire response is null when there is no run.
