# Analyser result

Every analyser returns one JSON object. `workbench.analysis.result.validate` checks it and `make_result` builds it.

```json
{
  "name": "levels", "version": "1.0.0", "sha256": "<source hash>", "scope": "keyup",
  "status": "ok",
  "values": {"peak_dev_hz": 357.3, "silent": false},
  "units": {"peak_dev_hz": "Hz"},
  "series": [{"name": "deviation", "unit": "Hz", "t0": 1.24, "dt": 0.001, "y": [0.4, -2.1],
              "zones": [{"lo": -100, "hi": 100, "label": "dead carrier"}]}],
  "verdict": null,
  "notes": []
}
```

| Field | Meaning |
| --- | --- |
| `name`, `version`, `sha256` | The analyser, its version and the SHA-256 of its source file |
| `scope` | `capture` (one result per run) or `keyup` (one per key-up) |
| `status` | `ok`, `error` or `timeout`. A non-ok result carries `error`, a plain-words message or the end of a traceback |
| `auto_mode_match` | Optional boolean on successful AM and SSB results. True when the strict automatic gate supports the measured mode, including in Expect. Older results may omit it |
| `values`, `units` | Named scalars (numbers, booleans or null) and the unit of each that has one |
| `series` | Plots. Time series: `{name, unit, t0, dt, y[], zones?}` with `t0` and `dt` in seconds on the capture clock. x-y series: `{name, unit, x[], x_unit, y[]}` with `x` the same length as `y`. A `y` entry may be null where there is no data. `zones` are shaded bands `{lo, hi, label}` in the series unit |
| `series` (spectrogram) | A packed spectrogram: `{name, kind: "spectrogram", t0, dt, f0, f1, db: [low, high], rows[][]}`. `rows[i][j]` is an 8-bit level (0-255, scaled between `db[0]` and `db[1]` decibels) at time `t0 + i*dt` seconds and frequency `f0 + j*(f1 - f0)/(columns - 1)` hertz. It has no `unit` or `y`. Analyser cards draw these series, including those returned by project analysers |
| `table` | Optional `{columns[], rows[][]}` |
| `density` | Optional list of 2-D histograms for the page to draw like a spectrogram: `{name, x0, dx, y0, dy, counts[][]}`. `counts[row][column]` is a non-negative integer count of the cell starting at `x0 + column*dx` and `y0 + row*dy` (row 0 at `y0`, so a page draws it with `y0` at the bottom). The units belong to the analyser: `fsk4`, `dmr` and `m17` use symbols on x (-1 to +1, the symbol instant at 0) and hertz on y. At most 256 by 256 cells, `x0`, `dx`, `y0`, `dy` finite with `dx` and `dy` above 0, every row the same length. The key is absent unless the analyser sets it |
| `verdict` | Null for the built-ins. A project's test fills it in |
| `notes` | Plain-words remarks (a clipped key-up, a truncated measurement) |
| `images`, `source`, `rev`, `profiles`, `references` | Only on a project's own analyser's result, with `source: "plugin"`: its images (`{file, caption, path}`, `path` inside the revision), the revision, the decode profiles and the SHA-256 of each reference file. Its `verdict` is `{status, reason, refs?}`. A read of a result may also show status `stale` with a `stale` reason. See the [analyser contract](analyser-contract.md) |

Decoded DMR, P25, NXDN and M17 voice can include `values.voice_t0_s`, the capture time in seconds of
sample zero of the 8 kHz PCM. The field is also available when decoding without writing a WAV. Digital
duration remains in `values.voice_s` and AM/SSB duration remains in `values.voice_seconds`. A digital WAV
can cover discontinuous audio. Its duration and origin do not describe the timing of every original frame.

`fsk4`, `dmr` and `m17` can use x-y series for their `histogram` (`x` in hertz, `y` in symbols), `response` (hertz, dB) and `coherence`, a
`table` of their three views, and `density` for the eyes (see [fsk4](../features/analysis/fsk4.md)).

A project's own analysers store their results under `analysis/rev-N/plugins/` (see the [plug-ins feature](../features/plugins/README.md)).

Capture-scope results are stored as `analysis/rev-N/<name>.json`; key-up results as
`analysis/rev-N/<name>.json` holding `{"keyups": {"<n>": result}}`. See the
[analysis feature](../features/analysis/README.md).

For M17, DMR, NXDN and P25 in Expect, an unsynced diagnostic is still `status: "ok"` with
`values.sync: false`. It is a measurement, not confirmation of the mode; some values may be absent when the
signal cannot support them. Detect instead records a skip when that mode's own sync is absent.
