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

Filtered FM, AM and SSB WAVs can carry `values.voice_t0_s`, the capture time in seconds of sample zero. Their duration is
`values.voice_seconds`. The original FM clip uses `values.start_s` and `values.duration_s`. See
[digital voice timing](#digital-voice-timing) for primary and listen WAVs.

The optional spectrogram named `playback audio` is computed from the quantized PCM of the WAV selected by the
Inspector. A joined digital span uses the listen WAV when available. A single over uses the primary WAV.
Its `t0` is the capture time of the centre of the first FFT window. It uses at most 400 rows and 160
frequency columns and sits in the complete per-key-up result referenced by `series_file`. Older FM
results may have only the discriminator's `af` plot. The Inspector uses `playback audio` for its audio lane.

LoRa, Meshtastic and MeshCore tables have `t_s` (preamble start in capture seconds) and `airtime_ms`
(the matching frame's time on air in milliseconds). The mesh analysers include both fields in each parsed
packet as well. Historical rows can omit `airtime_ms`. Read the table fields by column name.

`fsk4`, `dmr` and `m17` can use x-y series for their `histogram` (`x` in hertz, `y` in symbols), `response` (hertz, dB) and `coherence`, a
`table` of their three views, and `density` for the eyes (see [fsk4](../features/analysis/fsk4.md)).

A project's own analysers store their results under `analysis/rev-N/plugins/` (see the [plug-ins feature](../features/plugins/README.md)).

Capture-scope results are stored as `analysis/rev-N/<name>.json`; key-up results as
`analysis/rev-N/<name>.json` holding `{"keyups": {"<n>": result}}`. See the
[analysis feature](../features/analysis/README.md).

For M17, DMR, NXDN, dPMR and P25 in Expect, an unsynced diagnostic is still `status: "ok"` with
`values.sync: false`. It is a measurement, not confirmation of the mode; some values may be absent when the
signal cannot support them. Detect instead records a skip when that mode's own sync is absent.

## Digital voice timing

For DMR, P25, NXDN, dPMR and M17, `values.voice_t0_s` is the capture time of sample zero of the primary over's 8 kHz PCM.
It is available when decoding without writing a WAV. `values.voice_s` is that primary audio's duration. The
primary WAV can cover discontinuous audio.

The full per-key-up analyser result can also contain a top-level `voice_map`. Times in this map are seconds
on the capture clock. `GET .../revs/{rev}/keyups/{n}` supplies the map from the requested revision.

| Field | Meaning |
| --- | --- |
| `analysed_t0_s`, `analysed_t1_s` | Bounds of the analysed prefix, limited by the mode's cap |
| `transmissions[]` | Overs in time order. Each has a stable `id` in the result, RF bounds `t0_s` and `t1_s`, first voiced time `voice_t0_s` if found, `frames`, `frames_missing`, a plain `reason` or null, and `runs[]` |
| `runs[]` | Contiguous `t0_s` to `t1_s` intervals within the over. `decoded` marks playable PCM, `lost` marks missing records, `unavailable` marks periods without a frame or usable decoder output, and `non_voice` marks signalling |
| `voice_timeline_file`, `voice_timeline_t0_s`, `voice_timeline_s` | Optional revision-relative listen WAV, capture time at sample zero, and duration in seconds. Present when the revision has playable voice. |

The listen WAV contains 16-bit mono PCM placed at integer 8 kHz sample offsets from the analysed start.
Silence fills the analysed time without voice. The unanalysed tail is outside both the map and the WAV.
See [revision playback files](results-file.md#revision-playback-files).
