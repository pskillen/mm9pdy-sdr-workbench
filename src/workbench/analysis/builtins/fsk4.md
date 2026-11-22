# fsk4 1.0.0

Key-up scope. Measures a key-up that looks like **4-level FSK at 4800 symbols/s** (M17, DMR, NXDN96): the eye, the
four levels, an M17 decode and the FM path's response. It reads the signal and compares nothing with a known
transmitted vector (it is reference-free).

- **Gate.** The first step is a cheap check on the key-up's demodulated frequency: is there a symbol clock line within
  48 Hz of 4800 Hz, standing at least 10 times above the spectrum's median? A line near 4800 Hz that is too weak is skipped with "clock line too weak". Voice, 2-FSK, a dead carrier and noise fail
  it and get **no fsk4 result at all** (the revision's `fsk4.json` lists them under `skipped`, with the reason). A
  key-up shorter than 0.3 s is skipped too.
- **Method.** On the first 10 s of the key-up: find the carrier by its spectral centroid, mix it to zero, bring the
  channel to 192 kS/s (40 samples per symbol) with a 9 kHz low-pass, discriminate, and view the result three ways: the
  **raw** discriminator, a **matched** unit-energy root-raised-cosine filter (alpha 0.5, the M17 pulse) and an alpha 0.2
  filter. Each view gets four fitted levels, the best symbol phase, and an eye. The symbol clock is followed through the key-up (a straight line through the best phase of each half second), so a clock tens of ppm off 4800 Bd keeps its eye open; a note says when the measured rate is more than 0.1 Hz off 4800. The matched view is the headline: an
  ideal M17 signal reads **+-2400 Hz outer and +-800 Hz inner** there. The raw view reads higher (about +-2.6 kHz on an
  ideal signal) because the RRC pulse overshoots between symbols.
- **Two modes.** If under 10 % of the matched symbols sit near zero, the key-up is the **preamble** (alternating +3,
  -3: a near-pure 2400 Hz tone); otherwise it is **4fsk**. A preamble must also be a tone (at least 80 % of its power within 150 Hz of 2400 Hz); a two-level 4800 Bd signal that is not gets no result (skipped as "two-level or unknown 4800 Bd signal"). A steady 2400 Hz audio tone reads as a preamble.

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
fully open, 0 or below is closed), and for the other views `eye_open_raw` and `eye_open_rrc02`. When the raw eye is
open wider than the matched one, the transmitter shapes for a plain discriminator. The `table` holds all three views.

Preamble mode (`protocol` is none under `auto`, because a preamble has no frame to decode: set the project's `protocol` to compare it with a nominal): `preamble_raw_peak_hz` (99.5th percentile of the raw magnitude), `preamble_raw_rms_hz`,
`preamble_matched_hz`; `outer_hz` repeats the matched figure. No eyes, no ratio and no H(f).

Protocol: `protocol` (the project's `analysers.fsk4.options.protocol`, or with `auto` `m17` when the decode found a
sync, else null), `nominal_outer_hz`, `nominal_inner_hz` (+-2400 and +-800 for M17 and NXDN96, +-1944 and +-648 for
DMR), `outer_vs_nominal_pct`, `inner_vs_nominal_pct`.

M17 decode (both modes, through `dsp/m17.py` on the untrimmed key-up): `m17_sync_found`, `m17_frames`,
`m17_lsf_frames`, `m17_stream_frames`, `m17_packet_frames`, `m17_eot`, `m17_frames_expected` (the key-up's length over
40 ms), `m17_src`, `m17_dst`, `m17_lsf_crc_ok`, `m17_type_hex` (from the first LSF frame), `m17_lich_src`,
`m17_lich_dst` (rebuilt from the LICH chunks of the stream frames), `ber_est`, `ber_bits` and `ber_frames`. **`ber_est` is a lower bound**: the sum of the decoder's Viterbi path errors (the fewest errors that explain each frame) over the coded bits of the link setup, stream and packet frames it found, before error correction. Frames the decoder drops (stream frames with 15 or more corrected bits, a link setup frame whose CRC fails, frames it cannot sync) leave no trace, so a poor link under-reads. `ber_frames` is how many frames it covers and `ber_bits` how many bits; a result note says when that is under 80 % of `m17_frames_expected` or under 2000 bits ("BER covers N of M frames; the true rate is higher"). A 0.0 over one frame is not a perfect link. Compare `m17_frames` with `m17_frames_expected`.

H(f) (4fsk mode, at least 0.4 s): the FM path's frequency response, decision-directed. The matched view decides the
symbols, the ideal M17 baseband is rebuilt from them, and the transfer function between the two is estimated at 48 kHz.
Series `response` (dB, normalised to 1 kHz) and `coherence`, 5 Hz to 4 kHz; values `h_gain_hz_per_outer_1k` (hertz of
deviation per outer symbol at 1 kHz) and `h_db_35hz`, `h_db_300hz`, `h_db_2400hz`, `h_db_3000hz`. **H(f) is measured
against ideal M17 RRC:** a transmitter that shapes its symbols differently shows that shaping here as response.

Other series: `histogram` (the matched symbol-instant samples, 60 bins, hertz). `density` (4fsk mode): one 2-D
histogram per view (`raw`, `rrc0.5`, `rrc0.2`), 96 rows of hertz by 80 columns of time (-1 to +1 symbol, the symbol
instant at 0), for the page to draw as an eye.

## Caveats

- 4800 Bd only. DMR bursts are not split in time, so a DMR eye is smeared by the gaps between them.
- Only the first 10 s of a longer key-up is analysed, and a note says so. A key-up near a recorder gap may be smeared
  (a note says so).
- It does not classify transmitter shaping and does not measure occupied bandwidth.
- Options (`analysers.fsk4.options` in `project.json`): `protocol`, one of `auto` (default), `m17`, `dmr`, `nxdn96`.
