# Reading results without a browser

An agent (or a script) that wants a run's results does not need the page. The workbench writes them to disk.

## Where

Every run has a folder `<data>/runs/<project>/<run id>/` (by default `~/.local/share/sdr-workbench/runs/...`). After
the run stops, and after each re-analysis, the workbench rewrites `export/` inside it:

```
<run>/export/results.json    everything: run settings, each key-up's measurements and decode
<run>/export/keyups.csv      one row per key-up, for a spreadsheet or a quick look
<run>/export/power_snr.csv   the SNR timeline, 20 ms steps
```

Start with `keyups.csv` for an overview and `results.json` for detail. The files always describe the newest
analysis revision (`rev` in `results.json`; `provisional: true` means a mid-run pass over part of the capture).
Wait for a run to stop before trusting the numbers.

## What is in a row

`keyups.csv` columns: `n,t0_s,length_s,marker,level_db,snr_db,offset_hz,peak_dev_hz,rms_dev_audio_hz,silent,clip_frac,fsk_crc_ok,fsk_text`.

- `silent` is `true` when a carrier is up but its audio deviation is under 10 Hz RMS: a dead microphone. A CTCSS
  tone or a strong carrier does not hide it.
- `clip_frac` above 0.01 means the input clipped: lower the gain and record again.
- `fsk_crc_ok` is `true` when a data frame's CRC passed. `fsk_text` is the text it carried.

`results.json` holds the same numbers per analyser under `keyups[].values.<analyser>.values` (`levels`, `spectra`,
`audio`, `fsk2`), plus the decoded fields (`fsk2.values.fields.seq`, for example), which decode profile was used
(`fsk2.values.profile`, `profile_status`) and each analyser's version and source hash under `analysers`.
Every decode made with an unverified profile has the note `inferred`: treat it as a strong hint, not proof.

## Other files

The capture itself is `<run>/iq.u8` (unsigned 8-bit I/Q pairs; `run.json` gives the sample rate and frequency). Each
key-up's audio is `<run>/analysis/rev-<N>/clips/k<nn>.wav`, where `N` is `analysis.current_rev` in `run.json`.

## Over HTTP

With the pairing token, `GET /api/runs/<project>/<run id>/export/<name>` downloads `results.json`, `keyups.csv`,
`power_snr.csv`, `iq.u8` or `run.json`. See the [export reference](../reference/export.md) for every column and the
[decode profile reference](../reference/decode-profile.md) for how frames are decoded.
