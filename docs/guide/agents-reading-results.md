# Reading results without a browser

An agent (or a script) that wants a run's results does not need the page. The workbench writes them to disk.

## A reference pasted from the page

The workbench page has a **Copy unique reference** button (**Copy reference** on a phone) on the Project view, the
Results panel, a run's details in the Runs list, the Inspector header and Compare. A person pastes its text to you. It
is plain `name: value` lines, ending with a `how to read:` line that points at this page; the first names the kind and carries the reference,
`<project>[/<run>[/<revision>[/<key-up>]]]`:

```
SDR Workbench key-up d890-take3/20261122-131500-take3/2/3
project: d890-take3
run: 20261122-131500-take3 "B4 voice"
revision: 2
key-up: 3, at 1.70 s, 0.44 s long
run folder: /home/paddy/.local/share/sdr-workbench/runs/d890-take3/20261122-131500-take3
revision folder: /home/paddy/.local/share/sdr-workbench/runs/d890-take3/20261122-131500-take3/analysis/rev-2
api: /api/runs/d890-take3/20261122-131500-take3/revs/2/keyups/3
how to read: docs/guide/agents-reading-results.md in the sdr-workbench repo
```

A project block has `project folder:`, `runs folder:` and an `api` path; a run block has the run and revision lines and
no `key-up:`; a Compare copy is two key-up blocks and a `page:` line. The `revision:` line says `(provisional: covers
the capture so far)` while a run is still recording.

**Read the files first.** On the workbench computer:

1. `<run folder>/run.json`: the run's settings and `analysis.current_rev`.
2. `<revision folder>/summary.json`: `keyups[]` with `n`, `t0` and `t1`.
3. `<revision folder>/<analyser>.json` (`levels`, `spectra`, `audio`, `fsk2`, `fsk4`, `fm`, `p25`, `nxdn`): `keyups["<n>"]`, and any
   `series_file` it names (see "Series files" below).

**Mind the revision.**

- `export/` describes the **newest** revision only. If the pasted revision is older, read the revision folder, not
  `export/`, and say which revision you read.
- The workbench keeps the two newest revisions. If the revision folder is gone, a newer analysis replaced it: say so and
  offer the current one (`analysis.current_rev`) instead of reading it silently. Key-up numbers can differ between
  revisions.
- The page copies the revision it **shows**, which can be older than the newest: compare it with
  `analysis.current_rev`.

**Over HTTP.** `sdr-workbench pair --json` on the workbench computer (the command is in the workbench's `.venv/bin` if it is not on your PATH) prints `url`, `host`, `port` and `token`. Send
`Authorization: Bearer <token>` to the `url` it prints (scheme, host and port, for example `https://192.168.1.20:8766`) followed by the block's `api` path. Never ask the person to
paste the token, and never write it into a reply or a file. The block never contains it.

A four-part reference opens Compare in the page at `#/compare?a=<ref>`.

## Where

Every run has a folder `<data>/runs/<project>/<run id>/` (by default `~/.local/share/sdr-workbench/runs/...`). After
the run stops, and after each re-analysis, the workbench rewrites `export/` inside it:

```
<run>/export/results.json    everything: run settings, each key-up's measurements and decode
<run>/export/keyups.csv      one row per key-up, for a spreadsheet or a quick look
<run>/export/power_snr.csv   the SNR timeline, 20 ms steps
<run>/export/table.csv       the results table grouped by tags (sent, on air, decoded, typed counts, verdict)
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

A project's own analysers add `<analyser>_<value>` columns to `keyups.csv` for each of their scalar values (for
example `lab_vs_table_outer_hz`), so a custom measurement is in the overview without opening its files. Their
verdicts, series and tables are in the files described under "Series files" below.

## Reading an M17 or 4FSK key-up

A key-up with a 4800 Bd symbol clock (M17, DMR, NXDN96) has an `fsk4` result; others have none, and the `fsk4_*`
columns are empty for them (when no key-up has one, the columns are absent). In `keyups.csv`:

- `fsk4_mode` is `4fsk` for data and `preamble` for a steady 2400 Hz tone.
- For `4fsk`, `fsk4_outer_hz` and `fsk4_inner_hz` are the deviations through a matched filter, where an ideal M17
  signal reads 2400 and 800, and `fsk4_ratio` is inner over outer (0.333 ideal). `fsk4_eye_open` near 1 is a clean
  eye; near 0 or below, the symbols overlap. `fsk4_m17_src` and `fsk4_m17_dst` are the callsigns it decoded. In the CSV, text that a spreadsheet could read as a formula is written with a leading `'`, so the destination `@ALL` appears as `'@ALL`: strip one leading `'` when comparing (`results.json` has the real text). Numbers are never quoted.
- A DMR key-up (SYNC patterns on a 30 ms grid, often with the carrier off between bursts) has `fsk4_dmr_*` columns: `fsk4_dmr_colour_code`, `fsk4_dmr_call` (`group` or `private`), `fsk4_dmr_src`, `fsk4_dmr_dst` and the burst counts. Its `fsk4_eye_*` and deviation columns are read through DMR's alpha 0.2 filter over the bursts only (`fsk4_matched_view` says `rrc0.2`; an ideal signal reads 1944 and 648 Hz), and its `fsk4_ber_est` counts only the bits the public spec protects, never the voice bits. Compare `fsk4_dmr_bursts` with `fsk4_dmr_bursts_expected`. The Eye card shows the same values as plain lines (the call, the bursts, the embedded LC and the FEC BER: see [checking a DMR transmitter](m17-eye.md#checking-a-dmr-transmitter)).
- `fsk4_ber_est` is the M17 decoder's own estimate of the raw bit error rate. It is an estimate: it **under-reads on a
  poor link**, because the decoder discards frames it had to correct heavily. It is a lower bound, and `fsk4_ber_frames` says how many frames it covers: 0.0 over a handful of frames proves little. Compare `fsk4.values.m17_frames` with
  `m17_frames_expected` in `results.json`.
- **The preamble rule.** The M17 preamble is +3, -3 alternating symbols: after the filter it is a near-pure 2400 Hz
  tone. At the correct +-2400 Hz outer deviation it peaks at about 3.4 kHz raw (the square root of 2 times 2400)
  and reads about 2400 Hz as RMS or through the matched filter. Judge the outer level from `fsk4_preamble_raw_rms_hz` or
  `fsk4_preamble_matched_hz`, never from `fsk4_preamble_raw_peak_hz`: a 3.4 kHz raw peak on the preamble is correct,
  not 40 % over.

### Reading an M17 key-up's voice

An M17 key-up whose voice was decoded has `fsk4_voice_decoded` `true` and these columns (empty for any other key-up).
They are readings to weigh, never a verdict:

- `fsk4_voice_rms_dbfs` is the RMS of the decoded speech over the blocks above -55 dBFS: about -20 on a healthy radio.
  Under -30 is quiet, and under -36 the `fsk4_voice_quiet` flag is set. Quiet speech usually means low microphone
  gain, or a limiter held down by a DC offset.
- `fsk4_voice_low_share` is the share of the speech's energy under 300 Hz: about 0.15 healthy, over 0.5 boomy, over 0.7
  (`fsk4_voice_bass_heavy`) usually a DC offset, hum or rumble on the microphone signal before the encoder.
- `fsk4_c2_energy_median` (about 22 healthy; under 14 the encoder got a quiet signal, under 10 usually low gain) and
  `fsk4_c2_lsp1_min_share` (near 0 healthy; **near 1 is the signature of a DC offset** on the encoder's input) are read from the Codec 2 frames
  themselves, so they say what the encoder was given, not what the radio's audio path later did. Both are empty at
  Codec 2 1600.
- `fsk4_voice_active_share` near 0 (flag `fsk4_voice_silent`) is a muted microphone.
- A DM-32UV with a DC offset on its microphone path read -39 dBFS, 95 % under 300 Hz, energy median 8 and the first LSP
  pinned in 98 % of frames, with a perfect eye and BER: the eye and the bit errors say nothing about the voice.
- `fsk4_voice_decoded` `false` has a plain reason in `results.json` (`fsk4.values.voice_reason`): encrypted, packet or data only, no
  link setup frame, no voice frames, or no Codec 2 library on the workbench computer.

`results.json` has more under `keyups[].values.fsk4`: `voice_s`, `voice_frames`, `voice_frames_missing` (silence
made up for frames the decoder dropped), `voice_peak_dbfs`, and notes in words (for the faulty radio: "Quiet and mostly
bass, with the first LSP at its minimum ... likely sits on a DC offset"). Project tests can grade them: see
[writing a project](writing-a-project.md#tests).

`results.json` holds the rest under `keyups[].values.fsk4.values`: the raw and other-filter eye openings, the protocol
and the percentage off nominal, the M17 frame counts, and H(f), the FM path's response relative to ideal M17 pulse
shaping, as `h_db_35hz`, `h_db_300hz`, `h_db_2400hz` and `h_db_3000hz` (negative means droop). H(f) shows a
transmitter's own pulse shaping as response too, so read it as a comparison between runs, not an absolute fault.

**Check `decisions_reliable` first.** H(f), the fitted outer and inner levels and the ratio are worked out from the
symbols the analyser decided. When the eye is too closed (matched eye SNR under 6 dB) many of those decisions are
wrong: `decisions_reliable` is `false`, `decisions_reason` says why in words, there are no `h_*` values, and the levels
and ratio must not be quoted as measurements (a real closed-eye burst read outer 1450 Hz for a true 2400 and H(f) -3 dB
at 300 Hz for a true -15 dB). `keyups.csv` has the flag as `fsk4_decisions_reliable`.

## Series files

A key-up's series (the eye's histogram and response, a spectrogram, a project analyser's curve) are not in
`results.json` or the CSV. The revision folder `<run>/analysis/rev-<N>/` (`N` is `analysis.current_rev` in `run.json`)
holds one file per analyser with a **light** result for each key-up: its `values`, `units` and `notes`, with
`series: []` and a `series_file` naming the whole result. `series_file` is a path relative to the revision folder:

- a project's own analyser: `plugins/<name>.json` is `{"keyups": {"3": light result, ...}}` and its `series_file` is
  `plugins/<name>/k03.json` (`plugins/<name>/capture.json` for a capture-scope analyser);
- the built-ins that keep one: `fsk4/k02.json` and `spectra/k01.json`.

Open that file for the whole result: `series` (each `{name, unit, ...}` with its `x` and `y`, or `t0`, `dt` and `y`),
`table`, `density` and `images`. Over HTTP `GET /api/runs/<project>/<run id>/revs/<N>/keyups/<n>` returns every
analyser's whole result in place of the light copy, so a script that already has the token need not open files. A key-up
the `fsk4` gate turned away has no `fsk4` result; the same response then has `"skipped": {"fsk4": "<reason>"}` and
`fsk4.json` lists it under `skipped`.

## Scripting against a run

Anything beyond reading the files (for example the intersymbol interference by previous symbol, or a response measured
against a table) is a script of your own over `iq.u8` and the results. The workbench's virtual environment is the
only Python on the machine that is certain to have numpy and scipy, so run the script with it, from the workbench
checkout:

```bash
.venv/bin/python -I my_analysis.py <run folder>
```

`-I` is the same isolated mode the workbench runs project analysers in: it ignores the user's `PYTHON*` variables and
site folder and keeps the current folder off `sys.path`, so a stray `json.py` or `numpy.py` next to the script is not
imported. Say so in the script's header; put its own helper modules next to it and add that folder to `sys.path`
yourself. `from workbench.sdk import ...` and `workbench.analysis.keyup_audio` are importable there too (the package is
installed in that environment). The system `python3` has neither numpy nor scipy.

## Other files

The capture itself is `<run>/iq.u8` (unsigned 8-bit I/Q pairs; `run.json` gives the sample rate and frequency). Each
key-up's audio is `<run>/analysis/rev-<N>/clips/k<nn>.wav`, where `N` is `analysis.current_rev` in `run.json`. The
decoded voice of an M17 key-up is `<run>/analysis/rev-<N>/fsk4/k<nn>-voice.wav` (8 kHz mono; `fsk4.values.voice_file` names it), with `k<nn>-voice.mp3` beside it when the LAME library is installed (`fsk4.values.voice_mp3_file`; null otherwise).

## Over HTTP

With the pairing token, `GET /api/runs/<project>/<run id>/export/<name>` downloads `results.json`, `keyups.csv`,
`power_snr.csv`, `iq.u8` or `run.json`. See the [export reference](../reference/export.md) for every column and the
[decode profile reference](../reference/decode-profile.md) for how frames are decoded.
