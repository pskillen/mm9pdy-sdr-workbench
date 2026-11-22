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
`audio`, `fsk2`, `fsk4`), plus the decoded fields (`fsk2.values.fields.seq`, for example), which decode profile was used
(`fsk2.values.profile`, `profile_status`) and each analyser's version and source hash under `analysers`.
Every decode made with an unverified profile has the note `inferred`: treat it as a strong hint, not proof.

## Reading an M17 or 4FSK key-up

A key-up with a 4800 Bd symbol clock (M17, DMR, NXDN96) has an `fsk4` result; others have none, and the `fsk4_*`
columns are empty for them (when no key-up has one, the columns are absent). In `keyups.csv`:

- `fsk4_mode` is `4fsk` for data and `preamble` for a steady 2400 Hz tone.
- For `4fsk`, `fsk4_outer_hz` and `fsk4_inner_hz` are the deviations through a matched filter, where an ideal M17
  signal reads 2400 and 800, and `fsk4_ratio` is inner over outer (0.333 ideal). `fsk4_eye_open` near 1 is a clean
  eye; near 0 or below, the symbols overlap. `fsk4_m17_src` and `fsk4_m17_dst` are the callsigns it decoded. In the CSV, text that a spreadsheet could read as a formula is written with a leading `'`, so the destination `@ALL` appears as `'@ALL`: strip one leading `'` when comparing (`results.json` has the real text). Numbers are never quoted.
- `fsk4_ber_est` is the M17 decoder's own estimate of the raw bit error rate. It is an estimate: it **under-reads on a
  poor link**, because the decoder discards frames it had to correct heavily. It is a lower bound, and `fsk4_ber_frames` says how many frames it covers: 0.0 over a handful of frames proves little. Compare `fsk4.values.m17_frames` with
  `m17_frames_expected` in `results.json`.
- **The preamble rule.** The M17 preamble is +3, -3 alternating symbols: after the filter it is a near-pure 2400 Hz
  tone. At the correct +-2400 Hz outer deviation it peaks at about 3.4 kHz raw (the square root of 2 times 2400)
  and reads about 2400 Hz as RMS or through the matched filter. Judge the outer level from `fsk4_preamble_raw_rms_hz` or
  `fsk4_preamble_matched_hz`, never from `fsk4_preamble_raw_peak_hz`: a 3.4 kHz raw peak on the preamble is correct,
  not 40 % over.

`results.json` holds the rest under `keyups[].values.fsk4.values`: the raw and other-filter eye openings, the protocol
and the percentage off nominal, the M17 frame counts, and H(f), the FM path's response relative to ideal M17 pulse
shaping, as `h_db_35hz`, `h_db_300hz`, `h_db_2400hz` and `h_db_3000hz` (negative means droop). H(f) shows a
transmitter's own pulse shaping as response too, so read it as a comparison between runs, not an absolute fault.

**Check `decisions_reliable` first.** H(f), the fitted outer and inner levels and the ratio are worked out from the
symbols the analyser decided. When the eye is too closed (matched eye SNR under 6 dB) many of those decisions are
wrong: `decisions_reliable` is `false`, `decisions_reason` says why in words, there are no `h_*` values, and the levels
and ratio must not be quoted as measurements (a real closed-eye burst read outer 1450 Hz for a true 2400 and H(f) -3 dB
at 300 Hz for a true -15 dB). `keyups.csv` has the flag as `fsk4_decisions_reliable`.

## Other files

The capture itself is `<run>/iq.u8` (unsigned 8-bit I/Q pairs; `run.json` gives the sample rate and frequency). Each
key-up's audio is `<run>/analysis/rev-<N>/clips/k<nn>.wav`, where `N` is `analysis.current_rev` in `run.json`.

## Over HTTP

With the pairing token, `GET /api/runs/<project>/<run id>/export/<name>` downloads `results.json`, `keyups.csv`,
`power_snr.csv`, `iq.u8` or `run.json`. See the [export reference](../reference/export.md) for every column and the
[decode profile reference](../reference/decode-profile.md) for how frames are decoded.
