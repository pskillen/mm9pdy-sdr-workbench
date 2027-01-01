# Analysis

**Status:** In progress

An analysis worker reads a run's `iq.u8` in chunks, finds the key-ups and measures each one. It is a separate
process (`python -I -m workbench.analysis.worker <run_dir> --rev N`), so a long analysis cannot starve a recording
and a crash is a status, not a dead server. Memory does not grow with the run's length: the file is read through
a memory map in chunks and only small 10 ms and 20 ms series are held for the whole capture. It does grow with
one key-up at a time. `spectra`, `audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`, `dpmr` and `ysf`
share that key-up's 48 kHz baseband (about 23 MB a minute, cut at 120 s). `levels` streams. Results for each
key-up are written out as they are made, so the count of key-ups does not raise the peak.

[Key-up edits](keyup-edits.md) covers the targeted **Analyse as** pass, manual spans and the edit API.
[Transmission candidates](transmission-candidates.md) covers RF intervals and decode context within a key-up.

See [four-level pulse checks](pulse-checks.md), [D890 signalling](d890-signalling.md) and
[message and packet cards](message-packet-cards.md).

## Pipeline

1. **Stream.** `analysis/stream.py` splits the capture at the recorder's `rec.json` gaps into gap-free stretches and
   yields chunks of at most about 5 s (and 1 M samples), each with a little overlap so filter seams stay clean.
   The audio rate is exactly 48 kHz (`resample_poly`; 240 kS/s and 1.024 MS/s both work).
2. **Detect.** Power in 10 ms windows, a noise floor at the 20th percentile (of the quiet windows alone when a
   transmission fills more than three quarters of the capture; see
   [detector](../../../src/workbench/analysis/builtins/detector.md)), hot runs joined across gaps under 60 ms by default (configurable per project),
   then kept when the joined span holds at least 50 ms of hot time (so a DMR TDMA burst train is one key-up). No key-up spans the cut the recorder reported for a gap, and key-ups after the first gap are
   marked `after_gap`. The recorder notices a gap up to a second late, so a key-up ending within a second before a
   cut is marked `near_gap`: its end may be discontinuous.
3. **Measure.** For each key-up `levels` demodulates just that key-up (plus 200 ms either side), and `spectra`,
   `audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`, `dpmr` and `ysf` share one 48 kHz baseband of
   the same span (`analysis/keyup_audio.py`), capped at 120 s. `fsk4` first checks for a 4800 Bd symbol clock
   and needs it to give a result (see [fsk4](fsk4.md)). DMR and M17 require their own sync in automatic runs.
   See [DMR](dmr.md) for the TDMA gate and [M17](m17.md) for its sync check. `fm` gates on analog FM voice
   (see [fm](fm.md)). The AM and SSB gates independently check the complex baseband. [AM](am.md) · [SSB](ssb.md)
   `p25` needs the 4800 Bd clock and then a P25 frame sync (see [p25](p25.md)). `nxdn` needs a 2400 or 4800 Bd
   clock and then NXDN frame sync words on a frame grid (see [nxdn](nxdn.md)). `dpmr` needs a 2400 Bd clock, dPMR
   frame sync on its frame grid and a block whose CRC passes (see [dpmr](dpmr.md)). [YSF](ysf.md) needs a 4800 Bd clock and a checked FICH. All four acquire the clock, eye and sync
   separately for each RF candidate within the mode cap. `lora` reads original-rate IQ and requires a valid LoRa header in Detect (see [LoRa](lora.md)).
   [Meshtastic](meshtastic.md) and [MeshCore](meshcore.md) share that LoRa scan, even with LoRa's card off.
4. **Export.** The worker rewrites the run's `export/` folder as its last step (see
   [export](../../reference/export.md)).

`--upto-bytes B` analyses only the first `B` bytes (a provisional revision, for "analyse now" during a recording)
and `--threshold-db` changes the 10 dB detection threshold. `--only NAME` runs one analyser (the detector always
runs, as it defines the key-ups) and carries the other analyser's file over from the current revision; `NAME` may
also be one of the project's own analysers (`--plugin-memory-bytes` sets their memory limit; see
[plugins](../plugins/README.md)). Every revision, full or tests-only, also picks up the results files of the run's
[results actions](../actions/results-actions.md) into `external/<name>.json` (kept as they are when the action has not
run again), and the tests and the results table read them like analyser results.
`--no-point` writes the revision but leaves `run.json` for the caller to update. `--profile name@version`
(repeatable; default `bk4819-2fsk@1`) lists the decode profiles `fsk2` tries, `--project-dir` and `--data-dir` say
where to look for them (project, then shared, then built-in), and `--no-export` skips the export folder.

The [Inspector](../results-review/README.md#inspector) uses the applied **Analyse as** choice or the stored
preferred mode for playback and measurements. AM, SSB and digital voice can carry `voice_t0_s` to place WAV
sample zero on the capture clock. The full DMR, M17, P25, NXDN and dPMR key-up results also carry `voice_map` when there are
transmissions to report. It gives the analysed prefix, RF bounds, first voice timing, frame counts, failure reasons
and coverage runs. When any over has playable voice, analysis writes an 8 kHz listen WAV across the analysed prefix.
The Inspector uses it for joined spans and uses the primary WAV with `voice_t0_s` for a single over. The cards
and downloads show the first confirmed over with voice, or the first confirmed over if all are signalling.
See the [analyser result format](../../reference/analyser-result.md#digital-voice-timing) and
[Inspector Listen](../results-review/listen.md) for how the browser uses these fields.

Playback spectrograms use the quantized samples of the selected WAV and are stored with the complete per-key-up
result. LoRa and mesh tables carry per-packet preamble starts and airtime. See the
[Inspector lanes](../results-review/README.md#lanes-and-the-shared-axis).

The detector starts with `analysers.detector.options` from the run's project snapshot. Saved
[run overrides](keyup-edits.md#combined-edits) take precedence on subsequent analyses.
`hang_s` joins nearby hot runs and defaults to 0.06 s. `whole_capture` measures one key-up over all complete
windows in each recorder segment, including silence. Changes to these settings take effect on new runs.
See the [project format](../../reference/project-format.md).

## Revisions

Every analysis writes `analysis/rev-<N>/` into a temporary directory and renames it into place, so a reader never
sees half a revision, and a killed worker leaves the previous revision current (leftover temporary directories are
removed by the next write). Then `run.json` gains `analysis: {current_rev, revs[], provisional, upto_bytes,
threshold_db}`. At most two revisions are kept; the older one is deleted only after the newer one is written and
pointed at. Revisions are immutable.

| File in `rev-N/` | Content |
| --- | --- |
| `summary.json` | `{rev, provisional, upto_bytes, keyups: [{n, t0, t1, length_s, after_gap, near_gap, values, decode, decode_mode, eye, tags, step, marker, superseded, input}], errors}` for lists; the last five are bound from the run's timeline keys (see [timelines](../timelines/README.md): tags in force when the key-up started, the active step uid, the nearest marker, whether a redo set it aside, the typed input that covers its time); `decode` is a short `fsk2` summary or null, `eye` a short sync-confirmed `m17` or `dmr` summary with a generic `fsk4` fallback (mode, outer and inner deviation, ratio, eye opening and SNR, protocol, M17 source, destination and CRC, BER estimate, preamble levels, the voice flags and level readings) or null |
| `tests.json`, `table.json` | The votes and the computed run verdict; the [results table](../timelines/results-table.md) grouped by the project's tags. Both are rewritten by a tests-only pass |
| `detector.json` | One [analyser result](../../reference/analyser-result.md): floor, threshold, key-up table, `power`, `snr`, `channel_power` and `clip_frac` series |
| `levels.json`, `spectra.json`, `audio.json`, `fsk2.json` | `{keyups: {"1": result, ...}}`, one analyser result per key-up number. In `spectra.json` and `audio.json` successful results have `series: []` and a `series_file` |
| `audio/kNN.json` | Complete `audio` result, including the packed FM clip spectrogram when available |
| `fsk4.json` | `{keyups: {"2": light result, ...}, skipped: {"1": "no 4800 Bd symbol clock (strongest line 5295 Hz)", ...}}`. Only key-ups that pass the gate appear under `keyups`; the others are under `skipped` with the reason. Each light result keeps its `values`, `units` and `notes`, and has `series: []`, a `series_file` and no `density` or `table` (under 2.5 KB) |
| `am.json`, `ssb.json` | Per-key-up results in `keyups`, gate reasons in `skipped` and `explicit: true` when that mode was named in a rerun. |
| `am/kNN.json`, `ssb/kNN.json` | Offloaded AM or SSB plots, when present. |
| `am/kNN-voice.wav`, `ssb/kNN-voice.wav` | Demodulated 16-bit, 16 kHz mono PCM, when available. |
| `fm.json` | `{keyups: {"1": result, ...}, skipped: {"2": "dead carrier (no modulation above the noise)", ...}}`: light results with a `series_file` for each FM key-up and a reason for each skip |
| `fm/kNN.json`, `fm/kNN-voice.wav` | Full FM result with the playback spectrogram and a filtered 48 kHz mono WAV. The original is in `clips/kNN.wav`. |
| `p25.json` | Like `fsk4.json`: light results for the key-ups that pass the `p25` gate (no `density` or `table`; `series_file` names the whole one) and the reason for each one under `skipped` |
| `lora.json` | Light LoRa results and skip reasons |
| `lora/k01.json` | A key-up's complete LoRa result, including its frame table and symbol series |
| `meshtastic.json`, `meshcore.json` | Light mesh results and skip reasons |
| `meshtastic/k01.json`, `meshcore/k01.json` | A key-up's complete mesh result, including its packet table and parsed packets |
| `nxdn.json` | Like `p25.json`: light results for the key-ups that pass the `nxdn` gate and the reason for each one under `skipped` |
| `nxdn/k01.json`, `nxdn/1.frames`, `nxdn/1.json`, `nxdn/k01-voice.wav` | A key-up's whole `nxdn` result, its NXDN48 or half-rate NXDN96 AMBE+2 frames and description ([NXDN frames file](../../reference/nxdn-frames.md)) and, with an NXDN voice decoder set, decoded audio |
| `p25/k01.json`, `p25/1.frames`, `p25/1.json`, `p25/k01-voice.wav` | A key-up's whole `p25` result, its IMBE frames file and description ([P25 frames file](../../reference/p25-frames.md)) and, with a P25 voice decoder set, the voice it decoded |
| `spectra/k01.json`, ... | A key-up's whole `spectra` result with its spectrograms (about 285 KB each); `GET .../keyups/{n}` puts it back in place of the light copy |
| `fsk4/k02.json`, ... | A key-up's whole `fsk4` result: `values`, `table`, the `histogram`, `response` and `coherence` series and the three `density` eyes (about 120 KB); `GET .../keyups/{n}` puts it back |
| `dmr.json`, `m17.json` | Light mode results and skip reasons, with the complete figures in `dmr/kNN.json` and `m17/kNN.json`. |
| `dmr/kNN-voice.wav`, `m17/kNN-voice.wav` | Decoded 8 kHz mono WAV, with an MP3 alongside when made. The selected voice URL uses `?analyser=dmr` or `?analyser=m17`. |
| `dmr/2.frames`, `dmr/2.json` | The primary DMR over's AMBE+2 voice frames and description. Layout: [DMR frames file](../../reference/dmr-frames.md) |
| `ysf.json`, `ysf/k01.json` | Light results and skip reasons, then full YSF eyes, figures and per-over frame logs |
| `ysf/1.frames`, `ysf/1.json`, `ysf/k01-voice.wav`, `ysf/k01-listen.wav` | [YSF voice](ysf.md#voice) records and timing, with decoded audio and the capture-timed timeline when available |
| `dpmr.json` | Like `p25.json`: light results for the key-ups that pass the `dpmr` gate and the reason for each one under `skipped` |
| `dpmr/k01.json`, `dpmr/1.frames`, `dpmr/1.json`, `dpmr/k01-voice.wav` | A key-up's whole `dpmr` result, its AMBE+2 frames and description ([dPMR frames file](../../reference/dpmr-frames.md)) and, with a dPMR voice decoder set, decoded audio |
| `<mode>/transmissions/kNN/over-NN/` | Available per-over frame records and timing for DMR, P25, NXDN and dPMR, or stream descriptions and slot times for M17. |
| `<mode>/kNN-listen.wav` | 8 kHz mono PCM for the analysed span, with silence wherever there is no playable voice. |
| `clips/k01.wav`, ... | One WAV per key-up, written by `audio` and named by its `clip` value |
| `meta.json` | Revision number, provisional flag and byte limit |

An analyser that raises gets `status: "error"` and the end of its traceback; the others still run. The clips live
inside the revision, so a re-analysis writes the new revision's clips beside the old ones and a clip that is playing
is never cut off; `--only` copies the previous clips over when it keeps the previous `audio.json`, and the applicable analyser folders, including `spectra/`, `fsk4/`, `dmr/` and `m17/` over with their files (for `fsk4`, when its `keyups` and `skipped` together cover every key-up).

## Built-in analysers

| Analyser | Scope | Version | Reports |
| --- | --- | --- | --- |
| `detector` | capture | 1.3.0 | key-up times, noise floor and where it came from, power, SNR, in-channel power and clipping series |
| `levels` | key-up | 1.2.0 | level, SNR, offset (centroid and median), peak and RMS deviation (over the bursts only on a TDMA key-up), on-air share, `silent`, clip share, deviation and SNR series |
| `spectra` | key-up | 1.0.0 | packed RF and audio spectrograms (series kind `spectrogram`) |
| `audio` | key-up | 1.0.0 | a 48 kHz FM WAV clip with its start time, duration and playback spectrogram |
| `fsk2` | key-up | 1.1.0 | a generic 2-FSK decode under a [decode profile](../../reference/decode-profile.md): sync, CRC, bit rate, tones, `fields`, and the two-level eye: [details](fsk2.md) |
| `fsk4` | key-up | 2.2.0 | Generic 4800 Bd and 2400 Bd eyes, deviation, preamble, histogram and H(f); at 2400 Bd the standard dPMR and NXDN48 view and which pulse fits. [Details](fsk4.md) |
| `dmr` | key-up | 1.0.0 | Burst eyes, signalling, BER and voice frames. [Details](dmr.md) |
| `m17` | key-up | 1.2.0 | Eyes, callsigns, frames, BER and decoded voice. [Details](m17.md) |
| `p25` | key-up | 1.0.0 | P25 Phase 1 C4FM: eye and levels against ±1800 / ±600 Hz, NAC, frame counts, call IDs, encryption, BER estimate, the IMBE frames file and, with your own decoder set, the decoded voice; [details](p25.md) |
| `dtmf` | key-up | 1.0.0 | Opt-in DTMF digits from FM discriminator audio; [details](dtmf.md) |
| `text5rm` | key-up | 1.1.0 | 5RM messages and AES TEXT headers; [details](text.md) |
| `textk5` | key-up | 1.1.0 | K5 messages and CRC; [details](text.md) |
| `lora` | key-up | 1.1.0 | LoRa frame measurements, CRC and payload previews; [details](lora.md) |
| `meshtastic` | key-up | 1.0.0 | Meshtastic headers and public-channel contents. [Details](meshtastic.md) |
| `meshcore` | key-up | 1.0.0 | MeshCore routes, paths, adverts and Public channel contents. [Details](meshcore.md) |
| `nxdn` | key-up | 2.0.0 | NXDN48 and NXDN96, every figure through the standard receive filter with plain RRC as a labelled comparison: eye and levels against the rate's nominal, RAN, frame counts, call type and IDs, cipher type, BER estimate, AMBE+2 frames for NXDN48 and half-rate NXDN96 and, with your own decoder set, decoded voice. [Details](nxdn.md) |
| `ysf` | key-up | 1.0.0 | [Yaesu System Fusion](ysf.md) C4FM eye, FICH, DG-ID, callsigns, frame log, signalling errors and voice through the DMR or P25 decoder |
| `dpmr` | key-up | 1.0.0 | dPMR direct voice (dPMR446, Mode 1): eye and levels against the nominal, everything read through the standard receive filter with a plain RRC comparison beside it, colour code, called and own IDs, call mode and format, frame counts, BER estimate over the signalling, AMBE+2 frames and, with your own decoder set, decoded voice. [Details](dpmr.md) |
| `fm` | key-up | 1.2.0 | Filtered playback and analog FM measurements including carrier offset, peak and RMS deviation, CTCSS tone or DCS code, audio bandwidth, hum and SNR, with over-deviation and missing-tone flags; [details](fm.md) |
| `am` | key-up | 1.0.0 | Full-carrier AM level, offset, depth, over-modulation and demodulated audio. [Details](am.md) |
| `ssb` | key-up | 1.0.0 | USB and LSB selection, occupied band edges, leakage, wanted power and demodulated audio. [Details](ssb.md) |

For older projects and revisions, see [DMR and M17 migration](mode-migration.md). Definitions are in [levels.md](levels.md), [fsk4.md](fsk4.md), [dmr.md](dmr.md), [m17.md](m17.md), [fm.md](fm.md), [am.md](am.md), [ssb.md](ssb.md), [p25.md](p25.md), [nxdn.md](nxdn.md), [dpmr.md](dpmr.md) and next to each analyser (`analysis/builtins/*.md`). `levels`,
`fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`, `dpmr` and `ysf` cast no verdict: a pass or fail is a project's threshold test. `fsk2` remains generic. Open UV5R Mini TEXT formats ship as `text5rm` and `textk5`, off unless a project turns them on. Analyse as can run an absent opt-in mode on a key-up. AES TEXT is never decrypted. See [TEXT](text.md). The opt-in [DTMF](dtmf.md) mode reports tone digits without a checksum.

## Fixtures

Real UV-5R Mini and GD77 captures, and two real M17 captures for `m17`, are committed under `tests/fixtures/iq/`
(trimmed from longer recordings by `make_fixtures.py`) with regression tests that pin the measured values. See
[levels.md](levels.md#fixtures) and [m17.md](m17.md#fixtures-and-known-answers).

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
| `POST /api/runs/{project}/{id}/analyse` | 202; body `{now?, threshold_db?, only?}`. `now` is for a run still recording; `only` (an analyser name) re-runs just that one and carries the others over |
| `GET /api/runs/{project}/{id}/revs/{rev}/summary` | `summary.json` |
| `GET /api/runs/{project}/{id}/revs/{rev}/table` | `table.json`, the results table (404 for a revision made before tables) |
| `GET .../revs/{rev}/keyups/{n}` | `{n, results: {levels: result, spectra: result, audio: result, fsk2: result, fsk4: result, dmr: result, m17: result, fm: result, am: result, ssb: result, p25: result, nxdn: result, dpmr: result}}`. Built-in measurements depend on each mode's gate. |
| `GET .../revs/{rev}/capture` | the detector's result and series |
| `GET .../revs/{rev}/clips/{n}.wav` | the key-up's WAV clip (`audio/wav`) |
| `GET .../revs/{rev}/keyups/{n}/spectrogram?src=rf\|af&nfft=4096` | A detailed spectrogram computed from `iq.u8` on request and never stored: `{src, nfft, rate, t0, dt, f0, f1, df, db: [low, high], unit, height, width, levels, notes, compute_ms, total_ms}`, `levels` being base64 of `height` rows of `width` u8 levels (frequency rising). `rf` is −12.5 to +12.5 kHz in dBFS, `af` the FM discriminator 0 to 8 kHz in dB re 1 Hz. `af&analyser=am\|ssb\|fsk4\|p25\|nxdn\|dmr\|m17` (plus `timeline=1` for DMR, M17, NXDN or P25's listen WAV) reads that mode's WAV in the revision instead: dBFS, 0 to the lower of 8 kHz and half its rate, an FFT of about the same length in time as `nfft` at 48 kHz (1024 points for 16 kHz AM and SSB, 512 for 8 kHz voice), `clock: "wav"` and `t0` in seconds from the WAV's start; 404 when the key-up has no such WAV, 400 for `analyser` with `rf` or `timeline` with another mode. `nfft` is a power of two from 1024 to 16384 (400 otherwise); 404 for an unknown revision or key-up, 409 when the capture no longer matches the revision, 422 for a key-up shorter than one FFT, 503 when another spectrogram is being computed and two requests already wait for it (or one waited 15 s). See [results review](../results-review/README.md#detailed-spectrogram-expand). |
| `GET /api/runs/{project}/{run}/waterfall?t0=&t1=&f0=&f1=&rows=&cols=&nfft=auto&row=mean\|max` (and `/api/runs/current/waterfall`) | The whole capture as one picture for a window of file seconds and a band in Hz from the channel, computed from `iq.u8` on request and never stored: `{t0, t1, dt, f0, f1, col_hz, nfft, bin_hz, frames_per_row, sampled, rows, cols, row, gap_rows, carrier_dbfs, carrier_hz, levels, notes, compute_ms, rate, offset_hz, channel_hz, bandwidth_hz, duration_s, span, cuts}`, `levels` being base64 of `rows` x `cols` u8 values of `round(-2 x dBFS)`. 400 for an empty window or band or a bad `nfft`, 404 for an unknown run, 409 when the capture cannot be read or is empty, 422 for `rows` or `cols` out of range, 503 "Another spectrogram is being computed" (the gate it shares with the detailed spectrogram). See [waterfall](../results-review/waterfall.md). |
| `GET .../revs/{rev}/voice/{n}.wav`, `.mp3` | The decoded voice or demodulated audio. On the WAV route, `timeline=1` selects the listen WAV and requires `analyser=dmr`, `dpmr`, `m17`, `nxdn` or `p25`. An absent file returns 404. `download=1` adds the run ID to the WAV or MP3 filename. |
| `GET /api/runs/{project}/{id}/export/{name}` | a download (`Content-Disposition: attachment`): `results.json`, `keyups.csv`, `power_snr.csv`, `table.csv`, `iq.u8` or `run.json`; any other name is 404 |

The key-up route exposes relevant gate reasons in `skipped` using the revision’s frozen `skip_visibility` list.
Carried results retain their previous visibility; older revisions without the list use historical rules.

The [key-up edit routes](keyup-edits.md#edit-api) accept a pinned base revision and queue jobs through the
same lane. The [revision summary format](../../reference/run-folder.md#revision-summary) describes the edit fields.

The runs library (`GET /api/runs`, rename, delete, clear, `GET /api/disk`) is in
[results review](../results-review/library.md). `current` replaces `{project}/{id}` for the active or latest run. Revision responses are immutable
(`Cache-Control: private, max-age=31536000, immutable`) at their own `{project}/{id}` URL; the `current`
alias answers `no-store` because it names a different run over time.

After **Show** on a stopped run the desktop Bench switches to a review layout: the results list takes the left
column, the live column steps aside, and the band offers **Re-analyse** and **New run**.

The results list has a **Decode** column ("FSK 1200 · CRC ok · seq 3", or "no sync") with an **inferred** badge
until the decode profile is verified, and an **Export** menu with the three export files and the IQ capture. On a
phone the level, SNR, offset and RMS columns are hidden to make room for the decode. The IQ download is refused (and
hidden on a provisional list) while the run is still recording.

## Known gaps

- LoRa has capture and detection limits. [LoRa known gaps](lora.md#known-gaps)
- Meshtastic and MeshCore await a live receiver check. MeshCore hashtag channels can be read when their names are configured. [Meshtastic](meshtastic.md) · [MeshCore](meshcore.md)

- Project tests run after the analysers (see [tests and verdicts](../tests-and-verdicts/README.md)). A run's own project supplies its decode profiles (project folder first), the `levels`
  options and its own analysers, which run after the built-ins in their own processes; see [plugins](../plugins/README.md)
  and [projects](../projects/README.md).
- `spectra` packs 160 columns by merging whole groups of bins, so the RF spectrogram ends near +9.9 kHz, not +12.5 kHz
  (the prototype's packing; `f1` says where).
- `fsk2` departs from the prototype in one way: when the prototype's bit-clock search finds a sync word but no
  passing CRC, it searches again on a finer scale grid (0.0003 instead of 0.002). The prototype missed 128-byte
  frames at 1200 bit/s and 44- and 128-byte frames at 450 bit/s that way. Anything it decoded, and every non-decode,
  is reported as before. No real capture holds a sync word yet, so a real decode is still unproven.
- `fsk2` searches only the first 20 s of a key-up, `fsk4` the first 10 s, and `spectra` and `audio` stop at 120 s.
- The generic eye is 4800 Bd only. DMR and M17 measure up to 10 s per key-up. See the [Inspector cards](../results-review/eye-panel.md).
- AM and SSB have been checked on synthetic signals. See the real-radio checklists for [AM](am.md#real-radio-checklist)
  and [SSB](ssb.md#real-radio-checklist).
- `fm` can let weak unsynced digital signals through as voice and writes no audio of its own (see its [known gaps](fm.md#known-gaps)); its voice threshold has a small real-voice sample.
- `p25` has only been checked on synthetic signals; two spec constants are not cross-checked, and the voice path has only run against a stand-in decoder (see its [known gaps](p25.md#known-gaps)). The Inspector shows it as a P25 card with the Decoded voice row.
- `nxdn` handles half-rate NXDN96 voice, with a real-capture test against an independent extraction. Full-rate
  voice is unsupported. See [known gaps](nxdn.md#known-gaps).
- `dpmr` covers direct radio-to-radio voice only: no repeaters, no data payloads, and a scrambled call is
  recognised only by its version field. See [known gaps](dpmr.md#known-gaps).
- `power_snr.csv` times sit on the detector's 20 ms grid, up to 10 ms earlier than the prototype's.
- The channel width for the offset centroid and the silent threshold are project options (`analysers.levels.options`,
  defaulting to the run's frequency bandwidth, 12.5 kHz, and 10 Hz); the `bandwidth` tag does not set them yet.
- When almost none of a capture is quiet (under 100 ms by the SNR trace), hot windows come from the 20 ms SNR
  instead, which is less sharp at a key-up's edges, and the floor (and so `level_db`) is an estimate that takes the
  noise as flat across the baseband.
- Gaps are located only to the second (see `near_gap`).
- The phone has no review layout: it keeps its tabs and shows the list on **Results**.
- A hung worker is stopped after three minutes without a progress line, and a worker orphaned by a killed
  server is killed when the next server starts. A project's own analysers have a time limit each (`timeout_s`, and
  `status: timeout`); the built-ins have none.
- `keyups/{n}` returns every analyser file in the revision that holds a `keyups` map, and each of the project's own
  analysers' whole result from `plugins/`.
- A mid-run revision is replaced, not appended to: each Show swaps the whole list.

## Mode settings and revision summaries

FM, AM, SSB, M17, DMR, NXDN, dPMR, P25, YSF, LoRa, Meshtastic and MeshCore use Off, Detect or Expect. Detect is the default; each digital mode
requires its own sync. Expect permits a no-sync diagnostic, shown in amber, while Off excludes the mode.
See [mode migration](mode-migration.md) for backing up and updating a project. Named reruns request Expect
unless the mode is Off; physical measurement gates still apply.

Each summary row adds `decode_mode: {mode, values, sync?}` or null. Confirmed 2-FSK sync wins first, followed
by confirmed M17, DMR, NXDN, dPMR, P25, YSF, Meshtastic, MeshCore and LoRa in that order. AM and SSB results whose
strict automatic gate passed can win next. The remaining fallback order is FM, AM, SSB and then no-sync
digital diagnostics. Among those diagnostics the applied **Analyse as** choice comes first, followed by the same
digital order. The old `decode` and `eye` fields remain for older readers. `skip_visibility` is a list
of mode names whose stored skip reasons are relevant to the revision; targeted reruns carry the prior policy for
carried results. Older summaries use historical visibility rules.

M17, DMR, NXDN, dPMR, YSF and P25 each analyse up to 10 s by default. Set `max_analysed_s` for a mode to change
its limit within the key-up loader's 120 s cap. Generic `fsk4` keeps its 10 s limit. See the
[duration option and messages](../../reference/project-format.md#digital-key-up-duration).
