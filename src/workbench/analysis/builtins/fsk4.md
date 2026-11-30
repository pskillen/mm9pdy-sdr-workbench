# fsk4 1.5.0

Key-up scope. Measures a key-up that looks like **4-level FSK at 4800 symbols/s** (M17, DMR, NXDN96): the eye, the
four levels, an M17 or DMR decode and the FM path's response. It reads the signal and compares nothing with a known
transmitted vector (it is reference-free).

- **Gate.** The first step is a cheap check on the key-up's demodulated frequency: is there a symbol clock line within
  48 Hz of 4800 Hz, standing at least 10 times above the spectrum's median? A line near 4800 Hz that is too weak is skipped with "clock line too weak". Voice, 2-FSK, a dead carrier and noise fail
  it and get **no fsk4 result at all** (the revision's `fsk4.json` lists them under `skipped`, with the reason). A
  key-up shorter than 0.3 s is skipped too.
  **DMR is let in by its SYNC train.** A direct-mode DMR key-up is bursts with the carrier off between them, and the
  gaps' noise buries the clock line, so the gate fails. When the project's `protocol` is `auto` or `dmr`, a key-up
  that fails the clock test but comes in bursts (the carrier more than 10 dB above its own floor for part of the
  time) gets a second chance: the DMR decode runs, and two or more SYNC patterns on one 30 ms slot grid let it in.
- **Method.** On the first 10 s of the key-up: find the carrier by its spectral centroid, mix it to zero, bring the
  channel to 192 kS/s (40 samples per symbol) with a 9 kHz low-pass, discriminate, and view the result three ways: the
  **raw** discriminator, a **matched** unit-energy root-raised-cosine filter (alpha 0.5, the M17 pulse) and an alpha 0.2
  filter. Each view gets four fitted levels, the best symbol phase, and an eye. The symbol clock is followed through the key-up (a straight line through the best phase of each half second), so a clock tens of ppm off 4800 Bd keeps its eye open; a note says when the measured rate is more than 0.1 Hz off 4800. The matched view is the headline: an
  ideal M17 signal reads **+-2400 Hz outer and +-800 Hz inner** there. The raw view reads higher (about +-2.6 kHz on an
  ideal signal) because the RRC pulse overshoots between symbols.
- **DMR key-ups.** The decode (`dsp/dmr.py`, from ETSI TS 102 361-1 and -2) finds the SYNC patterns, fits the 30 ms
  slot grid, decodes each 132-symbol burst (slot type and colour code, BPTC data bursts, EMB, the embedded LC, the LC
  header and terminator with their Reed-Solomon check) and counts the bits the codes corrected. The eyes, levels and
  the histogram are then measured **over the decoded bursts' symbols only**, so the gaps leave no smear, and the
  headline view is DMR's own **RRC alpha 0.2** (`matched_view` says `rrc0.2`; `eye_open_rrc05` keeps the other).
  `symbol_rate_hz` comes from the SYNC train. H(f) is not measured on a bursty key-up (a 27.5 ms burst is shorter
  than one 85 ms analysis segment), with a note; a continuous DMR key-up keeps it, against alpha 0.2. With `auto` a
  DMR SYNC makes the protocol `dmr` and the M17 search is skipped; `protocol: dmr` skips it too, and `m17` or
  `nxdn96` skip the DMR decode. A bursty key-up with no SYNC is measured over its power envelope with each burst's
  ramps trimmed (1.5 ms), and a note says so.
- **Two modes.** A key-up is the **preamble** (alternating +3, -3: a near-pure 2400 Hz tone) when at least 80 % of its power sits within 150 Hz of 2400 Hz (the tone test, enough on its own, so a closed eye cannot hide a preamble), or when under 10 % of the matched symbols sit near zero; otherwise it is **4fsk**. Under 10 % near zero without the tone is a two-level 4800 Bd signal and gets no result (skipped as "two-level or unknown 4800 Bd signal"). A steady 2400 Hz audio tone reads as a preamble.
- **Can the decisions be trusted?** H(f), the fitted outer and inner levels and the ratio are **decision-directed**: they work from the symbols the matched view decided. On a closed eye many of those decisions are wrong, so the figures describe the wrong symbols. When the matched eye SNR is under 6 dB the result is flagged `decisions_reliable: false` with a plain reason, H(f) gives no figures, and its curve is marked `unreliable`.

## Reading T5 (the preamble)

The M17 preamble is +3, -3 alternating symbols: after the RRC filter it is a near-pure 2400 Hz tone. At the correct
+-2400 Hz outer deviation it **peaks at about +-3.4 kHz raw** (the square root of 2 times 2400) and reads **about 2400
Hz as RMS or through the matched filter**. Judge the outer level from the RMS or matched figure, never from the raw
peak: a 3.4 kHz raw peak on a preamble is correct, not 40 % over.

## Values

Always: `mode` (`4fsk` or `preamble`), `symbol_rate_hz`, `symbol_line` (the clock line's prominence), `carrier_offset_hz`,
`inner_share` (the share of symbols near zero), `symbols`, `analysed_s`, `outer_hz`.

4fsk mode (from the matched view, in hertz): `outer_hz`, `inner_hz`, `ratio` (inner over outer, 0.333 on an ideal M17
signal), `eye_snr_db` (the closest level gap over twice the RMS error), `eye_open` (the worst of the three gaps: 1 is
fully open, 0 or below is closed), and for the other views `eye_open_raw`, `eye_open_rrc02` and `eye_open_rrc05`; `matched_view` names the headline view (`rrc0.5`, or `rrc0.2` for DMR). When the raw eye is
open wider than the matched one, the transmitter shapes for a plain discriminator. The `table` holds all three views.

Reliability (4fsk mode): `decisions_reliable` (true, or false on a closed eye: the eye SNR is under 6 dB) and `decisions_reason` (null, or the plain reason; it is also one of the notes). When false, `outer_hz`, `inner_hz`, `ratio` and the fitted levels in the table are still given but are **not measurements**, and the `h_*` values are left out. When false, `outer_vs_nominal_pct` and `inner_vs_nominal_pct` are left out too. A revision made by fsk4 1.0.0 has no flag: that means unknown, not reliable; Re-analyse to get it.

Preamble mode (`protocol` is none under `auto`, because a preamble has no frame to decode: set the project's `protocol` to compare it with a nominal): `preamble_raw_peak_hz` (99.5th percentile of the raw magnitude), `preamble_raw_rms_hz`,
`preamble_matched_hz`; `outer_hz` repeats the matched figure. No eyes, no ratio and no H(f).

Protocol: `protocol` (the project's `analysers.fsk4.options.protocol`, or with `auto` `dmr` when the DMR decode found
SYNCs, `m17` when the M17 decode did, else null), `nominal_outer_hz`, `nominal_inner_hz` (+-2400 and +-800 for M17 and NXDN96, +-1944 and +-648 for
DMR), `outer_vs_nominal_pct`, `inner_vs_nominal_pct`.

M17 decode (both modes, through `dsp/m17.py` on the untrimmed key-up): `m17_sync_found`, `m17_frames`,
`m17_lsf_frames`, `m17_stream_frames`, `m17_packet_frames`, `m17_eot`, `m17_frames_expected` (the key-up's length over
40 ms), `m17_src`, `m17_dst`, `m17_lsf_crc_ok`, `m17_type_hex` (from the first LSF frame), `m17_lich_src`,
`m17_lich_dst` (rebuilt from the LICH chunks of the stream frames), `ber_est`, `ber_bits` and `ber_frames`. **`ber_est` is a lower bound**: the sum of the decoder's Viterbi path errors (the fewest errors that explain each frame) over the coded bits of the link setup, stream and packet frames it found, before error correction. Frames the decoder drops (stream frames with 15 or more corrected bits, a link setup frame whose CRC fails, frames it cannot sync) leave no trace, so a poor link under-reads. `ber_frames` is how many frames it covers and `ber_bits` how many bits; a result note says when that is under 80 % of `m17_frames_expected` or under 2000 bits ("BER covers N of M frames; the true rate is higher"). A 0.0 over one frame is not a perfect link. Compare `m17_frames` with `m17_frames_expected`.

DMR decode (`protocol` `auto` or `dmr`; `dmr_sync_found` is always there then, the rest when it is true):
`dmr_sync` (MS sourced, BS sourced, TDMA direct slot 1 or 2), `dmr_colour_code` (the most common over the slot types and
EMBs) and `dmr_colour_codes_seen`; burst counts `dmr_bursts`, `dmr_bursts_expected` (the analysed time over the 60 ms
burst period, or 30 ms continuous), `dmr_burst_share` (their ratio, for a test: expressions have no arithmetic),
`dmr_superframes` (voice SYNCs), `dmr_voice_bursts` (A to F), `dmr_lc_headers`, `dmr_terminators`, `dmr_csbk`,
`dmr_idle`, `dmr_pi_headers`, `dmr_data_other`, `dmr_burst_period_ms`, `dmr_continuous`, `dmr_on_air_share`; the call
`dmr_call` (group or private), `dmr_src`, `dmr_dst` (24-bit IDs), `dmr_service_options`, `dmr_privacy`, `dmr_lc_from`
(`header`, else `terminator`, else the most common checksum-good `embedded` LC), `dmr_lc_ok` (a header or terminator
passed Reed-Solomon), `dmr_embedded_lc_ok` and `dmr_embedded_lc_blocks`. Talker alias and GPS in the embedded LC are
not read.

**`ber_est` on DMR counts only the bits the public spec protects:** the SYNC (48 bits of each voice-A and data burst),
the slot type (20), the BPTC payload (196, only when its check passed), the EMB (16 of B to F), the embedded LC (128 per
complete B to E) and a burst F that is Null (32; an F that carries something else is left out). The 216 vocoder bits
of every voice burst are not counted, because their error correction belongs to AMBE+2, which the spec does not
define. So about 256 of the 1,584 bits a direct-mode superframe sends are counted, and the estimate is a **lower
bound** (a SYNC with many errors is never found, a failed BPTC is left out). `ber_frames` counts bursts; a note says
when that is under 80 % of `dmr_bursts_expected` or under 2000 bits.

DMR voice frames: the key-up's AMBE+2 voice is written, **undecoded**, as `dmr/{n}.frames` and `dmr/{n}.json` in the
revision (`n` is the key-up number), and `dmr_voice_frames` counts the 72-bit frames in it (three per voice burst,
erasures included). **The workbench does not decode them:** it applies no vocoder deinterleave or error correction and
names no decoder; the files are for a decoder the owner supplies. The exact layout is in `docs/reference/dmr-frames.md`.
With no decoder set the card's voice line stays "Voice not decoded" and points at the guide. A continuous key-up (`dmr_continuous`, a burst every 30 ms) gets no frames file, with a note, because two logical channels can interleave there.

**Owner's DMR voice decoder.** When `decoders.dmr` is set in the workbench config (the server reads it once at
start; see `docs/guide/voice-decoder.md`) and a DMR key-up has a frames file, `fsk4` runs the owner's program on it
(`{frames}` in, `{wav}` out: mono, 16-bit, 8000 Hz; `shell=False`, no stdin, 60 s by default, cwd a temp dir, 4 KB of
each output kept) and the WAV goes the way M17's voice does below: `voice_file`, `voice_mp3_file`, the readings and flags,
with `voice_codec` 2450 (AMBE+2), `voice_frames` the frames received and `voice_frames_missing` the erasures (silent
blocks, never counted). The Codec 2-only readings `c2_*` are null. `voice_decoder` is the program's name and
`voice_decoder_sha256` the SHA-256 of its file, set whether or not it succeeded. A non-zero exit, a timeout, no file or a
WAV of another format gives `voice_decoded` false, a `voice_reason` and a note; the rest of the key-up is unchanged. Audio
of another length than the frames is cut or padded, with a note. A key-up with no frames file (continuous, no voice)
runs no decoder and has no voice values. Changing the decoder gives a new revision on re-analysis.

Decoded voice (M17, when `m17_sync_found`): the M17 voice rebuilt with the system `libcodec2` and written as `fsk4/kNN-voice.wav` (8 kHz mono), named by `voice_file`, and, when the system `libmp3lame` is installed, as `fsk4/kNN-voice.mp3` (mono, 16 kHz, 24 kbit/s) named by `voice_mp3_file` (null otherwise, with a note saying why; the WAV is always written). `voice_decoded` is false, with `voice_reason` in plain words, for an encrypted or scrambled stream, packet or data-only mode, no link setup frame, no voice frames, or no libcodec2. Otherwise: `voice_codec` (3200 or 1600), `voice_s`, `voice_frames`, `voice_frames_missing` (absent frame numbers, filled with silence), `voice_frames_skipped` (a signed stream's authentication and signature frames) and the quality readings, all over the 20 ms blocks above **-55 dBFS** ("not silence"; made-up silence is never counted): `voice_active_share`, `voice_rms_dbfs` (about -20 healthy), `voice_peak_dbfs`, `voice_low_share` (energy under 300 Hz, about 0.15 healthy), `c2_energy_median` (Codec 2 energy index 0-31, about 22 healthy) and `c2_lsp1_min_share` (share of frames whose first LSP is at its minimum, near 0 healthy; near 1 is a DC offset or rumble on the encoder's input). The `c2_*` values are read from the bits of 3200 frames by the c2fx spec's layout and are null at 1600. Flags `voice_silent` (active share under 0.05), `voice_quiet` (RMS under -36 dBFS) and `voice_bass_heavy` (low share over 0.7) are **warnings, not verdicts**; a note says what a flagged reading usually points at. Every value's catalog text names its warn line.

H(f) (4fsk mode, at least 0.4 s): the FM path's frequency response, decision-directed. The matched view decides the
symbols, the ideal M17 baseband is rebuilt from them, and the transfer function between the two is estimated at 48 kHz.
When `decisions_reliable` is false there are no `h_*` values and the `response` series carries `"unreliable": true`: the curve is kept so a page can draw it greyed, not as a measurement. Series `response` (dB, normalised to 1 kHz) and `coherence`, 5 Hz to 4 kHz; values `h_gain_hz_per_outer_1k` (hertz of
deviation per outer symbol at 1 kHz) and `h_db_35hz`, `h_db_300hz`, `h_db_2400hz`, `h_db_3000hz`. **H(f) is measured
against ideal M17 RRC:** a transmitter that shapes its symbols differently shows that shaping here as response.

Other series: `histogram` (the matched symbol-instant samples, 60 bins, hertz). `density` (4fsk mode): one 2-D
histogram per view (`raw`, `rrc0.5`, `rrc0.2`), 96 rows of hertz by 80 columns of time (-1 to +1 symbol, the symbol
instant at 0), for the page to draw as an eye.

## Caveats

- 4800 Bd only. A DMR key-up's eyes are measured over its decoded bursts, not the gaps; with no SYNC found they fall back to the power envelope.
- A DMR key-up under 0.29 s stays skipped (a lone CSBK pair is 0.23 s). H(f) is not measured on bursty DMR. The DMR BER excludes the vocoder bits and reads low on a bad link. Talker alias is not read. A superframe whose burst A is not found is all erasures in the frames file, even if its B to F would decode. No frames file on a continuous key-up.
- Only the first 10 s of a longer key-up is analysed (the decoded voice too), and a note says so.
- Codec 2 adds a random phase that runs on across decodes in one process, so the same frames decoded twice in one process differ in unvoiced samples: the peak and the WAV samples move by about 1 to 2 dB, the other level readings by about 0.1 dB; a fresh process reproduces them exactly. A key-up near a recorder gap may be smeared
  (a note says so).
- It does not classify transmitter shaping and does not measure occupied bandwidth.
- Options (`analysers.fsk4.options` in `project.json`): `protocol`, one of `auto` (default), `m17`, `dmr`, `nxdn96`.
