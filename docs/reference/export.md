# Export folder

After every analysis revision the worker rewrites `<run>/export/`, so a person or an agent can read a run's results
from disk without a browser. Each file is replaced atomically (written beside it, then renamed), and
`results.json` is written last and names the revision it came from. The folder always describes the newest revision
written, including a provisional one made during a recording.

| File | Content |
| --- | --- |
| `results.json` | Everything below in one object |
| `keyups.csv` | One row per key-up |
| `power_snr.csv` | The SNR timeline, one row per 20 ms |

The same names (and `iq.u8`, the capture, and `run.json`) are served as downloads by
`GET /api/runs/{project}/{id}/export/{name}` with a token. Any other name is a 404.

## results.json

```json
{"run": {"project": "default", "id": "20261122-120000-free", "label": "Bench", "started": "2026-11-22T12:00:00+00:00",
         "frequency_hz": 433400000, "dongle": {"sample_rate": 240000, "offset_hz": 50000},
         "workbench": {"version": "0.1.0", "git_sha": "abc1234"}},
 "rev": 2, "provisional": false,
 "keyups": [{"n": 2, "t0": 1.7, "t1": 2.14, "length_s": 0.44, "tags": {}, "marker": "Voice (marker)",
             "after_gap": false, "near_gap": false,
             "values": {"levels": {"values": {"level_db": 37.7}, "status": "ok"},
                        "fsk2": {"values": {"crc_ok": true, "fields": {"seq": 3}}, "status": "ok"}}}],
 "analysers": [{"name": "detector", "version": "1.2.0", "sha256": "...", "status": "ok"}]}
```

- `run`: the run's identity and settings, copied from `run.json`.
- `rev`, `provisional`: the analysis revision, and whether it covers only the bytes written so far.
- `keyups[]`: `n`, `t0`, `t1` and `length_s` in seconds on the capture clock; `tags` (empty until tags exist);
  `marker`, the label of the nearest marker at or before the key-up's start, or null; `after_gap` and `near_gap`
  (see [analysis](../features/analysis/README.md)); and `values`, one entry per key-up analyser (`levels`,
  `spectra`, `audio`, `fsk2`) holding that analyser's scalar `values` and its `status`. Series (the deviation trace,
  the spectrograms) are not exported; read them from the revision API.
- `analysers[]`: each analyser's name, version, source SHA-256 and status (`error` if it failed for any key-up).
- Verdicts are not exported yet: built-in analysers cast none.

## keyups.csv

Header: `n,t0_s,length_s,marker,level_db,snr_db,offset_hz,peak_dev_hz,rms_dev_audio_hz,silent,clip_frac,fsk_crc_ok,fsk_text`.
One row per key-up. Empty cells are unknown. If any key-up carries tags, a `tag_<name>` column follows for each tag
name. A marker or decoded text that starts with `=`, `+`, `-` or `@` is written with a leading `'` so a
spreadsheet does not run it as a formula (`results.json` keeps the real text).

| Column | Meaning |
| --- | --- |
| `n` | Key-up number, as in the results list |
| `t0_s`, `length_s` | Start on the capture clock and duration, seconds |
| `marker` | As in `results.json` |
| `level_db`, `snr_db` | Mean power over the key-up against the noise floor, and the median SNR (see [levels](../features/analysis/levels.md)) |
| `offset_hz`, `peak_dev_hz`, `rms_dev_audio_hz` | Carrier offset (centroid), peak deviation, and RMS deviation 300 Hz to 3 kHz |
| `silent` | `true` or `false`: RMS deviation below 10 Hz |
| `clip_frac` | Fraction of samples at 0 or 255 |
| `fsk_crc_ok` | `true` when `fsk2` decoded a frame whose CRC passed; `false` otherwise; empty if `fsk2` did not run |
| `fsk_text` | The frame's text with trailing spaces removed, when a sync word was found |

## power_snr.csv

Header `t_s,power_db,snr_db,transmission`. One row per 20 ms step of the detector's SNR trace (steps with no data,
such as a recorder gap, are left out). `power_db` is the in-channel power the SNR is computed from (the detector's
`channel_power` series, the prototype's `power_db`); `snr_db` is the SNR described in [levels](../features/analysis/levels.md);
`transmission` is `1` inside a key-up and `0` outside.
