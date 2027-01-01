# Export folder

After an analysis revision is published, the workbench rewrites `<run>/export/` so a person or an agent can read
the results from disk. Each file is replaced atomically (written beside it, then renamed), and `results.json`
is written last and names the revision it came from. The export can describe a provisional revision made
during a recording. Compare its `rev` to `analysis.current_rev` in `run.json` to check for a newer revision.

| File | Content |
| --- | --- |
| `results.json` | Everything below in one object |
| `keyups.csv` | One row per key-up |
| `power_snr.csv` | The SNR timeline, one row per 20 ms |
| `table.csv` | The results table grouped by tags, one row per table row and a totals row (see below) |

The same names (and `iq.u8`, the capture, and `run.json`) are served as downloads by
`GET /api/runs/{project}/{id}/export/{name}` with a token. Any other name is a 404.

## results.json

```json
{"run": {"project": "default", "id": "20261122-120000-free", "label": "Bench", "started": "2026-11-22T12:00:00+00:00",
         "frequency_hz": 433400000, "dongle": {"sample_rate": 240000, "offset_hz": 50000},
         "workbench": {"version": "0.1.0", "git_sha": "abc1234"}},
 "rev": 2, "provisional": false,
 "verdict": {"status": "pass", "set_by_you": true, "computed": {"status": "fail", "source": "voice-has-audio",
              "reason": "needs levels.rms_dev_audio_hz >= 10; got ...", "keyup": 2},
             "override": {"status": "pass", "note": "Mic muted on purpose", "at": "2026-11-22T12:05:00+00:00", "device": "Phone"},
             "counts": {"pass": 1, "warn": 0, "fail": 1, "unrated": 0}, "errors": {"analysers": 0, "tests": 0, "items": []}},
 "keyups": [{"n": 2, "t0": 1.7, "t1": 2.14, "length_s": 0.44, "tags": {}, "marker": "Voice (marker)",
             "after_gap": false, "near_gap": false,
             "verdict": {"status": "fail", "source": "voice-has-audio", "reason": "needs levels.rms_dev_audio_hz >= 10; got ..."},
             "votes": [{"source": "voice-has-audio", "kind": "test", "status": "ok", "verdict": "fail", "reason": "...", "refs": []}],
             "values": {"levels": {"values": {"level_db": 37.7}, "status": "ok"},
                        "fsk2": {"values": {"crc_ok": true, "fields": {"seq": 3}}, "status": "ok"}}}],
 "analysers": [{"name": "detector", "version": "1.3.0", "sha256": "...", "status": "ok"}]}
```

- `run`: the run's identity and settings, copied from `run.json`.
- `rev`, `provisional`: the analysis revision, and whether it covers only the bytes written so far.
- `keyups[]`: `n`, `t0`, `t1` and `length_s` in seconds on the capture clock; `tags` (the tags in force when it started; empty for a free run); `step` (the step uid active then, or null),
  `superseded` (a redo set it aside) and `input` (typed values bound to it, `{}` when none);
  `marker`, the label of the nearest marker at or before the key-up's start, or null; `after_gap` and `near_gap`
  (see [analysis](../features/analysis/README.md)); and `values`, one entry per key-up analyser (`levels`,
  `spectra`, `audio`, `fsk2`, `fsk4`, `dmr` or `m17` among others) holding that analyser's scalar
  `values` and its `status`. Series (the deviation trace,
  the spectrograms) are not exported; read them from the revision API.
- `verdict`: the run's verdict. `computed` is the worst key-up verdict or run-scope vote with its `source` and the `keyup` it came from (`aborted: <reason>` for an aborted run); `override` is yours (`status`, `note`, `at`, `device`) when you set one, and `status` is the one the page shows (`set_by_you` says which). `counts` are the key-up verdicts, `errors` the analyser and test errors counted apart; they are never verdicts. Rewritten when you set or clear an override.
- A key-up's `verdict` is `{status, source, reason}` (the worst vote; `unrated` with no source when no test applies, null for a superseded key-up) and `votes[]` every vote: `{source, kind: test | analyser, status: ok | error | timeout, verdict, reason, refs, reads?, why?}`. `refs` are key-up numbers; an error vote has `verdict: null`. See [tests and verdicts](../features/tests-and-verdicts/README.md).
- `analysers[]`: each analyser's name, version, source SHA-256 and status (`error` if it failed for any key-up).
- Edited rows carry the [revision summary's edit fields](run-folder.md#revision-summary) when present.
  `manual` is the saved manual ID, `identity` is the resolved key-up identity and `analyse_as` is
  the applied choice object with its analyser name and saved identity.
- A project's own analysers (see [plugins](../features/plugins/README.md)) appear in `values` and `analysers[]` too, by their name, and their `values` entry also carries their `verdict` (`{status, reason, refs?}` or null). Built-in analysers cast no verdict. In `keyups.csv` a plug-in's scalar values are columns (below); its verdict, series and table are not.

## keyups.csv

Header: `n,t0_s,length_s,marker,level_db,snr_db,offset_hz,peak_dev_hz,rms_dev_audio_hz,silent,clip_frac,fsk_crc_ok,fsk_text,verdict,verdict_reason`.
One row per key-up. Empty cells are unknown. If any key-up carries a step or is superseded, `step,superseded`
columns follow the analyser columns. If any key-up carries tags, a `tag_<name>` column follows for each tag
name, then an `input_<name>` column for each typed field bound to a key-up. A marker or decoded text that starts with `=`, `+`, `-` or `@` is written with a leading `'` so a
spreadsheet does not run it as a formula (`results.json` keeps the real text; a destination such as `@ALL` is
written `'@ALL`; numbers are never quoted, so `-0.1` stays numeric).

The analyser columns are followed by `manual` if any row has a manual ID, then `analyse_as` if any row
has an applied choice, before any step, tag or input columns. These cells hold the manual ID and the
analyser name respectively. They are empty on rows without the corresponding field.

When any key-up has an `fsk4` result, forty-one more columns follow, before any tag columns: `fsk4_mode,
fsk4_outer_hz,fsk4_inner_hz,fsk4_ratio,fsk4_eye_open,fsk4_eye_snr_db,fsk4_m17_src,fsk4_m17_dst,fsk4_ber_est,fsk4_ber_frames,
fsk4_dmr_sync,fsk4_dmr_colour_code,fsk4_dmr_call,fsk4_dmr_src,fsk4_dmr_dst,fsk4_dmr_bursts,fsk4_dmr_bursts_expected,
fsk4_dmr_superframes,fsk4_dmr_terminators,fsk4_dmr_lc_ok,fsk4_matched_view,
fsk4_preamble_raw_peak_hz,fsk4_preamble_raw_rms_hz,fsk4_preamble_matched_hz,fsk4_decisions_reliable,
fsk4_voice_decoded,fsk4_voice_rms_dbfs,fsk4_voice_low_share,fsk4_c2_energy_median,fsk4_c2_lsp1_min_share,
fsk4_voice_active_share,fsk4_voice_silent,fsk4_voice_quiet,fsk4_voice_bass_heavy,
fsk4_shaped_outer_hz,fsk4_shaped_inner_hz,fsk4_shaped_ratio,fsk4_shaped_eye_open,fsk4_shaped_eye_snr_db,
fsk4_pulse_fit,fsk4_shaped_decisions_reliable`. The first thirty-four are the original column group and order. Current generic results fill
the eye and preamble fields and leave the legacy decode and voice fields blank.

The last seven are the 2400 Bd [standard view](../features/analysis/fsk4.md#the-2400-bd-standard-view), added
after the original group so no earlier column moves. They are blank at 4800 Bd.

| Columns | Meaning at 2400 Bd |
| --- | --- |
| `fsk4_outer_hz`, `fsk4_inner_hz`, `fsk4_ratio`, `fsk4_eye_open`, `fsk4_eye_snr_db`, `fsk4_decisions_reliable` | The **plain RRC α 0.2** view, as before the standard view was added (`fsk4_matched_view` is `rrc0.2`) |
| `fsk4_shaped_outer_hz`, `fsk4_shaped_inner_hz`, `fsk4_shaped_ratio`, `fsk4_shaped_eye_open`, `fsk4_shaped_eye_snr_db` | The **standard** dPMR and NXDN48 view (RRC α 0.2 divided by sinc): the figures the Eye card's headline shows. Nominal is ±1050 / ±350 Hz |
| `fsk4_pulse_fit` | `standard`, `plain_rrc` (the transmitter looks off standard) or `uncertain` |
| `fsk4_shaped_decisions_reliable` | `false` when the standard view's eye SNR is under 6 dB, so its levels are not measurements. `fsk4_decisions_reliable` is the plain view's flag |

A revision analysed before fsk4 2.2.0 has the two levels, the opening and the SNR of the standard view and
leaves `fsk4_shaped_ratio`, `fsk4_pulse_fit` and `fsk4_shaped_decisions_reliable` blank.

If any key-up has a built-in `dmr` or `m17` result, its CSV group follows any `fsk4_*` columns, DMR first.
Each group has a fixed order covering the eye figures, signalling, BER, reliability and voice readings.
Keys that already start with the mode name keep one prefix in the CSV. JSON and project expressions use
the complete scalar key inside the analyser result.

| CSV | Project expression | JSON scalar group |
| --- | --- | --- |
| `dmr_colour_code` | `dmr.dmr_colour_code` | `keyups[].values.dmr.values` |
| `m17_src` | `m17.m17_src` | `keyups[].values.m17.values` |
| `m17_voice_rms_dbfs` | `m17.voice_rms_dbfs` | `keyups[].values.m17.values` |

Missing values are blank and booleans use `true` and `false`. Stored combined revisions retain their
original `fsk4_*` data.

### FM audio

The FM readings stay in `results.json` under `keyups[].values.fm.values`. There are no FM-specific CSV columns.
When present, `voice_file` names the filtered WAV in the revision's `fm/` folder. The capture start is
`voice_t0_s` and the duration is `voice_seconds`. The original clip remains in `clips/`. Both use 48 kHz mono
16-bit PCM. Under `/api/runs/{project}/{run}/revs/{rev}/`, use the authenticated `voice/{n}.wav?analyser=fm`
for filtered audio or `clips/{n}.wav` for the original.

### AM and SSB

A successful built-in AM or SSB result on any key-up adds that mode's CSV group after the earlier mode groups,
with AM before SSB. The keys below are in column order. Add `am_` or `ssb_` for the CSV column and use
`am.<key>` or `ssb.<key>` in project expressions. JSON stores each key under
`keyups[].values.am.values` or `keyups[].values.ssb.values`.

| Mode | Keys in order |
| --- | --- |
| AM | `carrier_dbfs`, `carrier_offset_hz`, `positive_depth_pct`, `negative_depth_pct`, `mean_abs_depth_pct`, `over_modulation`, `audio_rms_pct`, `audio_bw_hz`, `hum_share`, `audio_pause_contrast_db`, `analysed_s`, `voice_file`, `voice_seconds` |
| SSB | `sideband`, `sideband_source`, `residual_carrier_dbc`, `opposite_sideband_suppression_db`, `rf_occupied_bw_hz`, `audio_low_hz`, `audio_high_hz`, `mean_power_dbfs`, `peak_envelope_dbfs`, `crest_factor_db`, `analysed_s`, `voice_file`, `voice_seconds` |

Unavailable readings leave blank cells. The mode result includes any explanatory notes. Historical custom
analysers named `am` or `ssb` export as plug-ins, with the usual column suffix when a name collides.

When `voice_file` is present, the revision contains `am/kNN-voice.wav` or `ssb/kNN-voice.wav`, with
`voice_seconds` giving the duration. Both modes write peak-normalized 16-bit, 16 kHz mono PCM. Fetch the
file with the pairing token or authenticated cookie at
`GET /api/runs/{project}/{run}/revs/{rev}/voice/{n}.wav?analyser=am` (or `analyser=ssb`).
Use `/api/runs/current/revs/{rev}/voice/{n}.wav` for the current run with the same selector.
Append `&download=1` to save it as `<run id>-kNN-voice.wav`. See [AM readings](../features/analysis/am.md#readings)
and [SSB readings](../features/analysis/ssb.md#readings) for units and conditions.

### LoRa

A LoRa result adds `lora_sf`, `lora_bw_hz`, `lora_cr`, `lora_sync_word`, `lora_preamble_symbols`, `lora_cfo_hz`, `lora_drift_ppm`, `lora_snr_db`, `lora_ldro`, `lora_header_ok`, `lora_crc_ok`, `lora_length`, `lora_time_on_air_ms`, `lora_frames`, `lora_frames_crc_ok`, `lora_frames_crc_failed` and `lora_payload_hex`. The sync word is hexadecimal text such as `0x2B`. Unavailable values are blank, including the CRC of a cut-off frame.

### Mesh packets

When a key-up has a Meshtastic or MeshCore result, the CSV gains that analyser's prefixed scalar columns,
including `meshtastic_sync` or `meshcore_sync`, packet and decryption counts, and fields from the first packet.
Meshtastic fields include `meshtastic_from`, `meshtastic_to`, the packet ID, hops, channel hash, port, text
and key label. MeshCore fields include `meshcore_route`, `meshcore_payload`, hops, advert name and type,
signature status, text and key label. Unavailable fields are blank.

In `results.json`, the `meshtastic` and `meshcore` entries also carry a `packets` array. Each packet includes
its parsed header and content, timestamp on the capture clock (`t_s`), LoRa sync word and CRC status. Text
and positions can appear in the JSON. Positions are kept out of the CSV.

### Project analyser columns

A project's own analysers add one `<analyser>_<value>` column for each scalar value (number, true or false, text or
null) any key-up got from them, after the built-in columns and before `step`: `lab_vs_table_outer_hz`, `fsk_frame_timing_preamble_bits`.
They are sorted by analyser, then value name; a key-up the analyser did not cover or that has no such value leaves the
cell empty, booleans read `true` or `false`, and text is quoted against formulas like any other. A name that would repeat
an existing column (a fixed column, a mode column, a `tag_<name>` or `input_<name>` column, or an earlier plug-in
column) gets `_2` added, then `_3`, and so on: a plug-in `tag` with a value `kind` becomes `tag_kind_2` when `tag_kind` is
a tag's column. The renaming depends only on the data, so the same run exports the same header. Without a project analyser the header is unchanged.

| Column | Meaning |
| --- | --- |
| `n` | Key-up number, as in the results list |
| `t0_s`, `length_s` | Start on the capture clock and duration, seconds |
| `marker` | As in `results.json` |
| `level_db`, `snr_db` | Mean power over the key-up against the noise floor, and the median SNR (see [levels](../features/analysis/levels.md)) |
| `offset_hz`, `peak_dev_hz`, `rms_dev_audio_hz` | Carrier offset (centroid), peak deviation, and RMS deviation 300 Hz to 3 kHz |
| `silent` | `true` or `false`: RMS deviation below 10 Hz |
| `clip_frac` | Fraction of samples at 0 or 255 (the page flags a key-up above 0.01) |
| `fsk_crc_ok` | `true` when `fsk2` decoded a frame whose CRC passed; `false` otherwise; empty if `fsk2` did not run |
| `fsk_text` | The frame's text with trailing spaces removed, when a sync word was found |
| `verdict`, `verdict_reason` | The key-up's verdict (`pass`, `warn`, `fail`, `unrated`) and the worst vote's `source: reason`'s reason; empty for a superseded key-up |
| `fsk4_mode` | `4fsk` (random 4-level data) or `preamble` (a steady 2400 Hz tone: the M17 preamble, or any such tone) |
| `p25_outer_hz`, `p25_inner_hz`, `p25_ratio`, `p25_eye_open`, `p25_eye_snr_db`, `p25_decisions_reliable` | P25 C4FM headline levels in Hz, ratio, opening, SNR and decision reliability |
| `nxdn_rate`, `nxdn_outer_hz`, `nxdn_inner_hz`, `nxdn_ratio`, `nxdn_eye_open`, `nxdn_eye_snr_db`, `nxdn_decisions_reliable` | NXDN rate (48 or 96) and the standard receive view. Each group appears when measured. Other modes and unsynchronised diagnostics leave the cells blank |
| `nxdn_frames`, `nxdn_frames_expected` | NXDN frames found through the standard receive filter, and the frame slots from the first frame found to the last |
| `nxdn_standard_read`, `nxdn_shaping` | `true` when the frames were read through the standard receive filter, as every NXDN column but the `plain_rrc` ones is; `false` when only the plain RRC comparison found frames (the counts are then 0 and the BER cells empty). Empty on a revision analysed before nxdn 2.0.0: when that result read its frames through plain RRC its frames, SACCH passes and BER are in the `nxdn_plain_rrc_*` columns and `nxdn_frames`, `nxdn_frames_expected` and `nxdn_ber_*` are empty; when it recorded no filter those are empty too; when it read through the standard filter they are filled as usual. The closer pulse match (`spec` or `plain_rrc`; `plain_rrc` means the transmitter looks off standard), empty when the eyes cannot say |
| `nxdn_ber_est`, `nxdn_ber_errors`, `nxdn_ber_bits` | The BER estimate over the signalling through the standard filter, its errors and the bits it covers |
| `nxdn_plain_rrc_eye_open`, `nxdn_plain_rrc_eye_snr_db`, `nxdn_plain_rrc_frames`, `nxdn_plain_rrc_sacch_ok`, `nxdn_plain_rrc_ber_est`, `nxdn_plain_rrc_ber_errors`, `nxdn_plain_rrc_ber_bits` | Comparison only: the eye, frames, SACCH passes and signalling errors through a plain RRC filter. Never report these in place of the standard ones |
| `m17_ber_timing` | `eye` when the M17 BER (`m17_ber_est`) counts each frame's errors at its most open eye, as m17 1.2.0 on does. Empty on a revision analysed before that: its BER is each frame's best-decoding timing and reads a little low |
| `ysf_outer_hz`, `ysf_inner_hz`, `ysf_ratio`, `ysf_eye_open`, `ysf_eye_snr_db`, `ysf_decisions_reliable` | Matched YSF eye and trust flag |
| `ysf_mode`, `ysf_call`, `ysf_dg_id`, `ysf_narrow` | FICH data type, call mode, digital group and deviation flag |
| `ysf_src`, `ysf_dst`, `ysf_uplink`, `ysf_downlink` | Checked callsign fields, blank when unavailable |
| `ysf_voice_frames`, `ysf_decoder_mode`, `ysf_voice_decoded` | Primary voice record count including erasures, decoder setting (dmr or p25) and outcome when a decoder ran |
| `ysf_frames`, `ysf_frames_expected`, `ysf_frame_share`, `ysf_headers`, `ysf_communications`, `ysf_terminators` | Frames and 100 ms slots between checked endpoints |
| `ysf_csd_ok`, `ysf_csd_failed`, `ysf_ber_est`, `ysf_ber_errors`, `ysf_ber_bits` | Callsign block checks and sync plus FICH error estimate |
| `dpmr_outer_hz`, `dpmr_inner_hz`, `dpmr_ratio`, `dpmr_eye_open`, `dpmr_eye_snr_db`, `dpmr_decisions_reliable` | dPMR levels and eye through the standard receive view |
| `dpmr_frames`, `dpmr_frames_expected`, `dpmr_cch_ok` | dPMR payload frames found, the frame slots a frame was expected in (from the header to the end frame, where they were read), and control channels whose CRC passed |
| `dpmr_start_known`, `dpmr_end_known` | Whether the header and the end frame were read. When one is false, frames lost at that edge are not in `dpmr_frames_expected` |
| `dpmr_colour_code`, `dpmr_mode`, `dpmr_format` | The colour code's 24 bits in hex, the call mode (`voice`, ...) and format (`peer-to-peer` or `all call`) |
| `dpmr_called_id`, `dpmr_called`, `dpmr_own_id`, `dpmr_own` | The called and own IDs: raw (`0x01FFFF`) and as the spec reads them (`Common ID 1`). Empty when no block that passed its CRC carried the ID |
| `dpmr_standard_read`, `dpmr_shaping` | `true` when the frames were read through the standard receive filter, as every dPMR column but the `plain_rrc` ones is; `false` when only the plain RRC comparison found frames. The closer pulse match (`spec` or `plain_rrc`) |
| `dpmr_ber_est`, `dpmr_ber_errors`, `dpmr_ber_bits`, `dpmr_voice_decoded` | The BER estimate over the signalling through the standard filter, its errors and the bits it covers, and whether your decoder decoded the voice |
| `dpmr_plain_rrc_eye_open`, `dpmr_plain_rrc_eye_snr_db`, `dpmr_plain_rrc_frames`, `dpmr_plain_rrc_cch_ok`, `dpmr_plain_rrc_ber_est`, `dpmr_plain_rrc_ber_errors`, `dpmr_plain_rrc_ber_bits` | Comparison only: the eye, frames, control channel passes and signalling errors through a plain RRC filter |
| `fsk4_outer_hz`, `fsk4_inner_hz`, `fsk4_ratio` | Outer and inner deviation read through the matched RRC filter, and inner over outer (0.333 for an ideal M17 signal). In `preamble` mode `fsk4_outer_hz` is the matched level and the other two are empty |
| `fsk4_eye_open`, `fsk4_eye_snr_db` | How open the matched eye is (1 is fully open, 0 or below closed) and its SNR |
| `fsk4_m17_src`, `fsk4_m17_dst` | Callsigns from the M17 link setup frame, when the decoder found one |
| `fsk4_dmr_sync`, `fsk4_dmr_colour_code` | DMR key-ups: the SYNC family (`MS sourced`, `BS sourced`, `TDMA direct, slot 1` or `slot 2`) and the colour code (0-15). Empty for any other key-up |
| `fsk4_dmr_call`, `fsk4_dmr_src`, `fsk4_dmr_dst`, `fsk4_dmr_lc_ok` | The call from the DMR LC: `group` or `private`, the 24-bit source and destination IDs (a destination is a talkgroup for a group call), and `true` when an LC header or terminator passed its Reed-Solomon check (`false` when the LC came only from the embedded LC) |
| `fsk4_dmr_bursts`, `fsk4_dmr_bursts_expected`, `fsk4_dmr_superframes`, `fsk4_dmr_terminators` | Bursts decoded, bursts the analysed time would hold, voice superframes found and terminator bursts found |
| `fsk4_matched_view` | The eye view the `fsk4_outer_hz`, `fsk4_inner_hz`, `fsk4_ratio`, `fsk4_eye_open` and `fsk4_eye_snr_db` columns read: `rrc0.5`, or `rrc0.2` (DMR's own receive filter) on a DMR key-up |
| `fsk4_ber_est`, `fsk4_ber_frames` | The decoder's own pre-error-correction bit error estimate and the number of frames it covers. On a DMR key-up it counts only the bits the public spec protects (SYNC, slot type, BPTC, EMB, embedded LC, a Null burst F; never the vocoder bits) and `fsk4_ber_frames` counts bursts. It is a **lower bound**: the decoder drops frames it cannot decode (15 or more corrected bits, a failed link setup CRC, no sync) and those leave no trace, so a poor link under-reads, and 0.0 over a few frames is not a perfect link. Compare the frame count with `m17_frames_expected` in `results.json` |
| `fsk4_decisions_reliable` | `true` when the symbol decisions can be trusted, `false` on a closed eye (the matched eye SNR is under 6 dB). When `false`, `fsk4_outer_hz`, `fsk4_inner_hz` and `fsk4_ratio` are **not measurements** (they are fitted to symbols that were decided wrongly) and `results.json` has no `h_*` values. Empty for a preamble key-up |
| `fsk4_preamble_raw_peak_hz`, `fsk4_preamble_raw_rms_hz`, `fsk4_preamble_matched_hz` | Preamble mode only. Read the outer level from the RMS or matched figure, not the raw peak (see [fsk4](../features/analysis/fsk4.md#reading-the-preamble-t5)) |
| `fsk4_voice_decoded` | `true` when the key-up's voice was decoded to audio (M17, or DMR through the owner's decoder), `false` when it was not (encrypted, packet or data only, no link setup frame, no libcodec2, or the DMR decoder failed: `results.json` has `voice_reason`), empty with no M17 sync and no DMR decoder result |
| `fsk4_voice_rms_dbfs`, `fsk4_voice_active_share` | RMS of the decoded speech over the 20 ms blocks above -55 dBFS ("not silence"), about -20 on a healthy radio; and the share of blocks that are not silence (near 0 is a muted microphone) |
| `fsk4_voice_low_share` | Share of the speech's energy under 300 Hz, about 0.15 on healthy speech; over 0.5 is boomy and over 0.7 usually a DC offset, hum or rumble on the microphone signal before the encoder |
| `fsk4_c2_energy_median`, `fsk4_c2_lsp1_min_share` | Read from the bits of Codec 2 3200 frames that are not silence: the median energy index (0-31, about 22 healthy; under 10 usually low microphone gain) and the share of frames whose first LSP is at its minimum (near 0 healthy; near 1 a DC offset on the encoder's input). Empty at 1600 |
| `fsk4_voice_silent`, `fsk4_voice_quiet`, `fsk4_voice_bass_heavy` | Warning flags, never a verdict: active share under 0.05, RMS under -36 dBFS, low share over 0.7 |
| Voice files | The mode result in `results.json` names the WAV and optional MP3 through `voice_file` and `voice_mp3_file`. The files live in the revision's `dmr/` or `m17/` folder. `GET .../revs/{rev}/voice/{n}.wav` and `.mp3` accept `?analyser=dmr` or `?analyser=m17`. Legacy files under `fsk4/` keep their unqualified URLs. |
| `<analyser>_<value>` | A project's own analyser's scalar value for this key-up (see above) |

## power_snr.csv

Header `t_s,power_db,snr_db,transmission`. One row per 20 ms step of the detector's SNR trace (steps with no data,
such as a recorder gap, are left out). `power_db` is the in-channel power the SNR is computed from (the detector's
`channel_power` series, the prototype's `power_db`); `snr_db` is the SNR described in [levels](../features/analysis/levels.md);
`transmission` is `1` inside a key-up and `0` outside.

## table.csv

The [results table](../features/timelines/results-table.md) of the revision. Header: a `tag_<name>` column for each of the
project's `group_by` tags, then one column per table column by its `id` (`sent,on_air,decoded`, any `{id, label, count}`
columns such as `rx_good,rx_bad,rx_drop`, `verdict`). One row per table row, in the order each combination first
appeared, then a last row whose first tag cell is `total`. A tag a key-up lacked reads `—`. Counts are numbers and `verdict` is
`pass`, `unrated`, `warn` or `fail`. Superseded key-ups are in no count. The file is absent for a revision made before
tables existed and for none else; a run with no group-by tag has a header that starts with `row` and only the totals row (`total`). Text that a spreadsheet would read as a formula gets a leading `'`, as in `keyups.csv`.

Expect may produce a digital result with `status: "ok"` and `values.sync: false`; this is a diagnostic, not
frame-sync confirmation. The revision summary's `decode_mode` and `skip_visibility` fields are described in
[analysis](../features/analysis/README.md#mode-settings-and-revision-summaries).

### TEXT

`keyups.csv` includes `text5rm_*` and `textk5_*` values when available, including text, check status and modem measurements. For a 5RM reply, `text5rm_sender` is the radio that heard and acknowledged the message; `text5rm_reply_to_sender` and `text5rm_reply_to_number` identify the original message. AES TEXT exports only the clear header, never text or raw bytes.
