# fsk4: 4-level FSK eyes, levels, and M17 and DMR decode

The built-in `fsk4` analyser (key-up scope) measures a transmission that looks like **4-level FSK at 4800 symbols/s**:
M17, DMR and NXDN96. It reports the carrier offset and symbol clock, three **eyes** (raw discriminator, matched RRC
alpha 0.5, RRC alpha 0.2) stored as 2-D density data, the outer and inner deviation and their ratio, a symbol
histogram, eye SNR and opening, an **M17 decode** or a **DMR decode** with the decoder's own bit error estimate, the M17
**decoded voice** (an 8 kHz WAV and four voice-quality readings) and the
decision-directed frequency response H(f) of the FM path. The values reach
`summary.json` (`eye`), `results.json` and `keyups.csv` (see [export](../../reference/export.md)), and
`GET .../keyups/{n}` returns the whole result. The method and every value are also in the analyser's own sidecar,
`src/workbench/analysis/builtins/fsk4.md`, which the Project view shows.

It is **reference-free** by design: it never compares the signal with a known transmitted vector (a lab burst table).
The BER is the decoder's own estimate and H(f) is decision-directed (it rebuilds the ideal signal from the symbols it
decided). A table-based BER belongs in a project's own analyser once project analysers run.

## Pipeline

1. **Gate.** Built-in analysers always run, so `fsk4` runs on every key-up and its first step is cheap: the symbol
   clock line of the first 10 s of the key-up's 48 kHz discriminator (the spectrum of the squared derivative, 1.5 to
   12 kHz). It must lie within 48 Hz of 4800 Hz and stand at least 10 times above the band's median (a clock too weak says so), and the key-up must
   be about 0.3 s or longer. Otherwise the key-up gets **no fsk4 result**: `fsk4.json` lists it under `skipped` with
   the reason ("no 4800 Bd symbol clock (strongest line 5295 Hz)"). Voice, 2-FSK, a dead carrier and noise fail the gate;
   measured lines are 28 to 555 for M17 bursts and 6 to 19 for voice. A 4 s key-up is turned away in about 5 ms.
   **A DMR key-up gets a second chance.** Its carrier is off between bursts, and the noise in the gaps buries the clock
   line (the owner's DM-32UV run reads 4635 and 3259 Hz). With `protocol` `auto` or `dmr`, a key-up that fails the
   clock test but comes in bursts is run through the DMR decode (step 6) and let in when two or more SYNC patterns sit
   on one 30 ms slot grid; its clock line is then recomputed with the gaps zeroed.
2. **Front end.** The carrier is found by its spectral centroid within +-6 kHz, mixed to zero, brought to 192 kS/s
   (40 samples per symbol), low-passed at 9 kHz and discriminated, with the median removed. The untrimmed signal feeds
   the M17 decode (the link setup frame sits 40 to 80 ms in); 50 ms is trimmed off each end for every eye statistic.
3. **Three views.** (On a DMR key-up they are measured over the decoded bursts' symbols only, with the alpha 0.2 view the
   headline: see [DMR](#dmr).) The **raw** discriminator, a **matched** unit-energy root-raised-cosine filter (alpha 0.5, the M17
   pulse) and an alpha 0.2 filter. Each gets four levels (1-D k-means), the symbol phase that fits them best (followed through the key-up by a straight line through the best phase of each half second, measured on the matched view, so a clock tens of ppm off 4800 Bd keeps the eye open; a note appears when the rate reads more than 0.1 Hz off), the outer
   and inner deviation, the ratio, the eye SNR and the worst eye opening.
4. **Mode.** If at least 80 % of the key-up's power sits within 150 Hz of 2400 Hz (the tone test) it is the
   **preamble** (alternating +3, -3), whatever the eye looks like: a closed eye spreads a tone's sampled values, so the
   share of symbols near zero (`inner_share`) no longer reads small, and a real T5 key-up (`inner_share` 0.48) was
   called 4fsk by that test alone. A key-up with under 10 % of its matched symbols near zero that is not a tone is a
   two-level signal and is skipped. Otherwise it is **4fsk**.
5. **Can the decisions be trusted?** (4fsk mode) The fitted outer and inner levels, the ratio and H(f) are
   decision-directed. The matched eye SNR decides: under 6 dB the result carries `decisions_reliable: false` and a
   plain reason (see [Reliability](#reliability-on-a-closed-eye)).
6. **DMR decode** (`protocol` `auto` or `dmr`). `dsp/dmr.py` on the untrimmed signal: see [DMR](#dmr).
   **M17 decode.** `dsp/m17.py` on the untrimmed signal, unless the key-up is DMR (a DMR SYNC under `auto`, or
   `protocol: dmr`): link setup frame sync, callsigns, CRC, frame counts, and `ber_est`.
7. **H(f)** (4fsk mode, 0.4 s or more; no figures when the decisions are unreliable; not on a bursty DMR key-up). The matched view decides the symbols, the ideal M17 baseband is rebuilt from
   them, and the transfer function is estimated at 48 kHz (4096-point segments), normalised at 1 kHz.
8. **Density.** One 96 by 80 histogram per view of every trace of 2 symbols (symbol instant at x = 0), from -R to +R
   hertz, with R at least 3600 and 1.5 times the raw view's outer level, rounded up to 100. Counted in blocks, so the
   traces are never all in memory at once. The page applies its own log scale.

## Why the matched view is the headline

Deviation is read through a **unit-energy matched RRC** (alpha 0.5), scaled so an ideal M17 signal reads **+-2400 Hz
outer and +-800 Hz inner**. The raw discriminator reads about +-2576 / +-865 on the same ideal signal, because the RRC
pulse overshoots between symbols. A transmitter that shapes for a plain discriminator shows a raw eye that opens wider
than the matched one (the M17 capture `m17-155000` does). The alpha 0.2 view and the three openings are kept side by
side (`eye_open_raw`, `eye_open`, `eye_open_rrc02`) ; `fsk4` does not classify transmit shaping.

## DMR

`dsp/dmr.py` decodes direct-mode and continuous DMR from ETSI TS 102 361-1 and -2 only (no other decoder was read):

- **SYNC search.** The 24-symbol pattern of each of the nine SYNCs of Table 9.2 is correlated, normalised, with the
  symbol stream of an RRC alpha 0.2 filter (DMR's receive filter) at every one of the 40 sample phases. The strongest
  hit anchors a 30 ms slot grid (144 symbols); a line through every hit's position against its slot number follows a
  clock that is not exactly 4800 Bd, and a hit more than 2 symbols off the grid is dropped, so a SYNC-like run inside
  vocoder bits cannot make a burst. A voice SYNC is burst A; B to F follow at the burst period (60 ms direct, 30 ms
  continuous) and are kept when their EMB is within distance 2 of a QR(16,7,6) codeword and carries the over's colour code.
- **Each burst.** A phase fit of plus or minus 3 samples, levels (gain and DC) from the burst's own SYNC (or the
  nearest one for B to F), decisions at 0 and plus or minus 2/3 of the outer level. A data burst's slot type is read by
  Golay(20,8) (colour code, Data Type); its BPTC(196,96) payload is iterated over its Hamming rows and columns, then
  a voice LC header or terminator is checked by RS(12,9) under its Table B.21 mask, and a CSBK, PI header or data
  header by CRC-CCITT under its mask. The embedded LC of B to E is Hamming(16,11,4) rows, a column parity and the
  five-bit checksum.
- **Identity.** The LC of the over comes from the first Reed-Solomon-good voice LC header, else a good terminator,
  else the most common checksum-good embedded group or private call; `dmr_lc_from` says which, and a note appears when
  an embedded LC and the header disagree. FLCO 0 is a group call (the destination is the talkgroup), FLCO 3 a private
  call. Talker alias and GPS blocks are counted, not read.
- **Symbol rate.** A straight line through every SYNC burst's position against its slot number gives
  `symbol_rate_hz` (4799.96 to 4799.97 on the committed 1.5 s slices, 4799.99 to 4800.00 on whole real overs): the clock line cannot find 4800 on a bursty
  key-up with speech.
- **Eyes and levels over the bursts only.** The headline eye, deviations and `eye_open` come from the **alpha 0.2**
  view, read at the decoded bursts' 132 symbol instants each: the nominal is defined through that filter (a synthetic
  over reads 1946 / 650 Hz through alpha 0.2 against 1912 / 641 through alpha 0.5). `matched_view` names the view
  and `eye_open_rrc05` keeps the other. The raw and alpha 0.5 views use the same instants, each moved up to 4 samples
  to its best fit. A bursty key-up with no SYNC falls back to the power envelope with 1.5 ms trimmed from each burst
  edge (the PA ramp), and a note says so.
- **`ber_est`** counts the SYNC, slot type, BPTC payload (when its check passed), EMB, embedded LC and a Null burst F,
  never the vocoder bits: see the sidecar for the table. It tracks the true raw bit error rate on a synthetic over
  (0.11 % against 0.11 % at 3 dB below the noise floor) and reads low on a bad link.
- **Voice frames.** The 216 vocoder bits of each voice burst are written, in three 72-bit frames, to
  `dmr/{n}.frames` with a `dmr/{n}.json` description: see the [DMR frames file](../../reference/dmr-frames.md). The
  workbench does not decode them; it can hand them to the owner's own decoder (see [Decoded voice](#decoded-voice)).
- **Not measured.** H(f) on a bursty key-up (a 27.5 ms burst is shorter than one 85 ms segment).

## Reliability on a closed eye

H(f), the fitted outer and inner levels and the ratio all start from the symbols the matched view **decided**. On a
closed eye those decisions are wrong too often and the figures describe the wrong symbols. On the first real bench
project (the D890 M17 take 3, five closed-eye bursts) 47 % of the symbols were wrong against the transmitted table; the
analyser read outer 1450 Hz for a true 2400, and H(f) -3 dB at 300 Hz where the true path was -15 dB.

The gate is the **matched eye SNR**: `eye_snr_db` under **6 dB** (`MIN_DECISION_SNR_DB`) sets `decisions_reliable` false
and `decisions_reason` to a plain sentence, which is also a note. Then:

- H(f) gives no `h_*` values; the `response` series stays but carries `"unreliable": true` so a page can draw it greyed.
- `outer_vs_nominal_pct` and `inner_vs_nominal_pct` are left out.
- `outer_hz`, `inner_hz`, `ratio` and the table's fitted levels are still reported (they say how the eye looks) but are
  **not measurements**. The card strikes them through; `keyups.csv` has `fsk4_decisions_reliable`.
- `ber_est` and the M17 decode do not depend on the decisions and are untouched.

Why 6 dB and not the eye opening (about 0.3): the opening is a 1st-to-99th-percentile worst case. The lossy synthetic
burst opens only 0.25 yet decides its symbols correctly and gives a true H(f) (-2.9 dB at 35 Hz against the channel's
-2.4); the real clipped `m17-154528` opens 0.31 with an eye SNR of 7.2 dB and decodes 77 frames. The eye SNR separates
the cases that mislead:

| Case | Eye opening | Eye SNR | M17 frames | H(f) against the known channel |
| --- | --- | --- | --- | --- |
| Ideal synthetic burst | 0.98 | 40 dB | 50 | exact |
| Lossy synthetic (3 kHz low-pass, 30 Hz high-pass) | 0.25 | 9.0 dB | 49 | 35 Hz within 0.5 dB |
| Real `m17-154528` | 0.31 | 7.2 dB | 77 | not known |
| Low-passed at 2.2 kHz | 0.14 | 7.6 dB | 48 | exact |
| High-passed at 60 Hz | 0.03 | 6.0 dB (on the threshold) | 25 | 100 Hz within 1 dB |
| High-passed at 100 Hz | 0.03 | 5.0 dB | 0 | 100 Hz reads -6.2 dB, true -9.6 |
| High-passed at 150 Hz | 0.03 | 4.7 dB | 0 | 100 Hz reads -8.5 dB, true -12.8 |
| High-passed at 600 Hz | 0.02 | 3.4 dB | 0 | 300 Hz reads +0.5 dB, true -5.8 |
| Real D890 take 3, five bursts | 0.02 | 2.6 to 3.1 dB | 0 | 300 Hz reads -3 dB, true -15 |

Above 6 dB, H(f) held within about 2 dB of the channel in every case swept; at 5 dB and below the low end reads several
dB too flat. 6 dB is also about one symbol in thirty wrong if the error were Gaussian, and a closed eye is far worse.

**Clipping does not explain the closed eye.** The take-3 run clipped about 5 % of the samples in each key-up (9 % in the
T5 key-up). A hard-clipped FM carrier keeps its zero crossings: an ideal burst with 38 to 77 % of its samples clipped still
reads outer 2402 Hz, eye SNR 40 dB, and decodes all 50 frames. The closed eye is the radio's audio path (a high-pass
removes the low end that holds the symbols' DC and slow content), which a synthetic burst through a 100 to 600 Hz
high-pass reproduces. Clipping only matters through the key-up's clip warning.

## Reading the preamble (T5)

The M17 preamble is +3, -3 alternating symbols: after the RRC filter it is a near-pure 2400 Hz tone. At the correct
+-2400 Hz outer deviation it **peaks at about +-3.4 kHz raw** (the square root of 2 times 2400) and reads **about 2400
Hz as RMS or through the matched filter**. Judge the outer level from the RMS or matched figure, never from the raw
peak: a 3.4 kHz raw peak on the preamble is correct, not 40 % over.

On the synthetic preamble at +-2400 Hz the analyser reads raw peak 3490 Hz, raw RMS 2408 Hz and matched 2412 Hz. The
`levels` analyser on the same key-up reads `peak_dev_hz` 3479. A key-up is a preamble when it is a tone (at least 80 % of its power within 150 Hz of 2400 Hz); the tone test is enough on its own. A two-level 4800 Bd signal that is not a tone is skipped as "two-level or unknown 4800 Bd signal". On the real take-3 key-up 6 (1.38 s, peak 2398 to 2402 Hz) the preamble reads RMS 1268 and matched 1477 Hz against a transmitted 2400: that radio's audio path sags a 2.4 kHz tone to 0.62. A steady 2400 Hz audio tone passes the gate with a strong 4800 Hz line (the squared tone's second harmonic) and reads as a preamble, by design. Under `protocol: auto` a preamble gets no protocol (it has no frame to decode), so set the project's `protocol` (for example `m17`) to get `outer_vs_nominal_pct`. In preamble mode there are no eyes, ratio or H(f), and `outer_hz` repeats the matched level.

## Values

See the sidecar for the list. Summary: always `mode`, `symbol_rate_hz`, `symbol_line`, `carrier_offset_hz`,
`inner_share`, `symbols`, `analysed_s`, `outer_hz`; in 4fsk mode `inner_hz`, `ratio`, `eye_snr_db`, `eye_open`,
`eye_open_raw`, `eye_open_rrc02`, `eye_open_rrc05`, `matched_view`; in preamble mode `preamble_raw_peak_hz`, `preamble_raw_rms_hz`,
`preamble_matched_hz`; `protocol` with `nominal_outer_hz`, `nominal_inner_hz` and the signed percentage differences;
`decisions_reliable` and `decisions_reason` (4fsk mode); `dmr_*` for the DMR decode and its voice frames count; `m17_*` for the decode with `ber_est`, `ber_bits` and `ber_frames`; `voice_*` and `c2_*` for the decoded voice (see [Decoded voice](#decoded-voice)); `h_*` for H(f) (left out when the decisions are unreliable). Series: `histogram`, `response`, `coherence`
(x-y). `table`: one row per view. `density`: `raw`, `rrc0.5`, `rrc0.2`. Values are scalars or short strings.

**The protocol** is the project's `analysers.fsk4.options.protocol` (`auto`, `m17`, `dmr`, `nxdn96`; see the
[project format](../../reference/project-format.md)); `auto` resolves to `dmr` when the DMR decode found SYNCs, to `m17` when the
M17 decode found one, and to none otherwise, and with none the nominal comparison is left out and a note says so.

**`ber_est` is a lower bound**: the sum of the decoder's Viterbi path errors (the fewest errors that explain each frame) over the coded bits of the link setup, stream and packet frames it found, before error correction. Frames the decoder drops (stream frames with 15 or more corrected bits, a link setup frame whose CRC fails, frames it cannot sync) leave no trace, so a poor link under-reads. `ber_frames` is how many frames it covers and `ber_bits` how many bits; a result note says when that is under 80 % of `m17_frames_expected` or under 2000 bits ("BER covers N of M frames; the true rate is higher"). A 0.0 over one frame is not a perfect link.

**H(f)** is measured against ideal M17 RRC: a transmitter that shapes its symbols differently shows that shaping here
as response.

**Reading low by about 2 % on the outer level.** An analyser that reads an ideal lab burst through the 48 kHz
`keyup.audio` can come out 2 % low (2351 Hz for 2400) while `fsk4` reads 2402. The demodulation is not at fault. The cause is
removing the **median** of the key-up: the median of a 4-level signal is anywhere between its two inner levels, 369 Hz
from zero on the lab burst, and a gain fitted after that reads 2350 (the mean of the symbols, 155 Hz off, reads 2384).
With nothing removed the same track reads 2401. The channel low-pass (flat to 15 kHz), the one-sample discriminator
(+0.4 % at 2.4 kHz) and the uint8 noise floor (the reading is the same at 20 to 90 dB) are not the cause. `fsk4` removes the
median in its front end but centres on the mean of its four fitted levels afterwards, so it is not affected. See the
[analyser contract](../../reference/analyser-contract.md).

## Decoded voice

**DMR, with the owner's decoder.** When `decoders.dmr` is set in the workbench config, the voice of a DMR key-up that
has a frames file is decoded by that program: `fsk4` runs it (one argv list; `{frames}` and `{wav}` replaced; no
shell, no stdin, a temporary working folder, a 60 s timeout, the last 4 KB of its output kept) and reads back its mono
16-bit 8000 Hz WAV. From there it is M17's voice: the same readings, flags, WAV and MP3, with `voice_codec` 2450 and
the Codec 2-only `c2_*` readings null. Frames that were erasures are silent and never counted. `voice_decoder` and
`voice_decoder_sha256` say which program decoded it. Any failure is `voice_decoded` false with a plain reason and a
note and never costs the key-up its other results. The server reads the setting once at start. The guide page is
[Voice decoder](../../guide/voice-decoder.md); the repository ships, names and links no decoder.

**M17.**
For a key-up where the M17 decoder found a sync, `fsk4` also decodes the **voice** to audio with the system
`libcodec2` (loaded through ctypes; nothing else runs) and writes it as an 8 kHz mono WAV, `fsk4/k{nn}-voice.wav`, in
the revision. `voice_file` names it and `GET /api/runs/.../revs/{rev}/voice/{n}.wav` serves it (`?download=1` saves it
as `<run id>-k03-voice.wav`; the token is needed as everywhere). When the system `libmp3lame` is installed (found like
`libcodec2`: sonames through ctypes, then the library folders; never `ctypes.util.find_library`, which would start
ldconfig and gcc) the analysis also writes `fsk4/k{nn}-voice.mp3` (mono, 16 kHz, 24 kbit/s), `voice_mp3_file` names it
and `.../voice/{n}.mp3` serves it. Without the library, or if the encoder fails, the WAV is still written,
`voice_mp3_file` is null and a note says "MP3 not made: the LAME library (libmp3lame) is not installed on the workbench
computer." A DMR or NXDN key-up, or one with no M17 sync, gets no
voice values at all.

**What gets decoded.** The first link setup frame whose CRC passes says what the stream is; with none, the first one
rebuilt from the LICH chunks of the stream frames does. Both TYPE layouts are read (`layout` in the decoded frame):
the older one the radios send today (spec 2.1.1: a zero top nibble, bit 0 stream, bits 1-2 the data type, bits 3-4 encryption, bit 11 Signed Stream) and
the 3.0.0-draft one (Payload, Encryption, Signed, Meta, CAN). Voice (3200) is two 20 ms Codec 2 frames per stream
frame; voice and data (1600) is one 40 ms frame in the first eight bytes. Frames with 1 to 14 corrected bits are used
as they are. A frame number that is absent between the first and last decoded one is replaced by 40 ms of silence so
the audio keeps real time, and counted (`voice_frames_missing`); a signed stream (the Signed Stream bit of either layout) ends with an Authentication Frame (frame number 0x7FFB) and four
signature frames (0x7FFC to 0x7FFF): those five are not voice and are left out and counted (`voice_frames_skipped`). The 10 s cap of the rest of fsk4 applies to the voice too.

**When it is not decoded** `voice_decoded` is false and `voice_reason` says why in one plain line: "Encrypted (AES
128): the voice cannot be decoded without the key." (or "Scrambled (8-bit)"; any link setup that says encrypted
stops the audio), "Packet mode: no voice in this transmission.", "Data-only stream: no voice.", "No link setup frame
was recovered, so the codec is unknown and the voice was not decoded.", "No voice frames were decoded.", or "Codec 2
is not installed on the workbench computer (libcodec2), so the voice was not decoded." The rest of fsk4 is unchanged
in every case, and an error in the voice step is caught as "The voice could not be decoded: ...".

**Not silence.** One definition runs through every level value: a 20 ms block of the decoded audio above **-55 dBFS**.
Codec 2 decodes digital silence at about -72 dBFS and the faulty radio below (the quietest speech) sat near -47, so
-55 keeps speech and drops silence. The blocks made up for missing frames are never counted. At 3200 one block is one
Codec 2 frame, so the `c2_*` values use the same frames.

**The four voice-quality values** (decision: they exist because a DM-32UV transmitted speech about 20 dB quiet and
mostly bass while the eye and BER were perfect and nothing flagged it). They are **warnings for a person or a
project test to weigh. Nothing in fsk4 gives a verdict on them.**

| Value | Healthy | Warn at | What a bad reading points at |
| --- | --- | --- | --- |
| `voice_rms_dbfs` (RMS over the blocks that are not silence) | about -20 | under -30 | low microphone gain, or a limiter held down by a DC offset |
| `voice_low_share` (energy under 300 Hz, Hann-windowed 20 ms blocks, 1024-point spectra summed) | about 0.15 | over 0.5 | a DC offset, hum or rumble on the microphone signal before the encoder |
| `c2_energy_median` (Codec 2 energy index 0-31, 1.5625 dB a step, 3200 only) | about 22 | under 14 | the encoder got a quiet signal; under 10 usually low microphone gain |
| `c2_lsp1_min_share` (share of frames whose first LSP index is 0, i.e. 25 Hz, 3200 only) | near 0 | over 0.8 | a DC offset (or strong sub-50 Hz rumble) on the encoder's input pins it |

The two `c2_*` values are read straight from the bits by the layout in the c2fx project's MIT clean-room spec of the
3200 frame (energy index at bits 9-13, first LSP delta index at bits 14-18, both Gray coded; bit 0 is the most
significant bit of byte 0): the spec's worked frame is a unit test. Codec 2's own source was not read. They are
**null at 1600** (the spec covers 3200 only) and when every block is silence.

**Flags and the hint.** The values set three flags, which the summary row and `keyups.csv` carry: `voice_silent` (under
5 % of the blocks are not silence: a muted microphone), `voice_quiet` (`voice_rms_dbfs` under -36) and
`voice_bass_heavy` (`voice_low_share` over 0.7). They are flags, never a verdict. When one is set, or the first LSP is
pinned (over 0.8), or the energy median is under 10, a result note says what the reading usually points at, for
example "Quiet and mostly bass, with the first LSP at its minimum in 98 % of frames: the microphone signal likely
sits on a DC offset or strong rumble before the encoder. Check the mic path's DC blocking and gain."

**A ready-made project test** (warn lines only; it passes a healthy voice, warns on anything else that decoded, and
never fails) is in [writing a project](../../guide/writing-a-project.md#tests).

**Codec 2 is not deterministic across decodes in one process.** It adds a random phase to unvoiced sound from a
generator that runs on across decoder instances, so decoding the same frames twice in one process gives different
unvoiced samples (measured: 20 dB sample-wise SNR against `c2dec`, RMS within 0.1 dB). A revision is reproducible
(one fresh worker process per analysis, key-ups in order). Within one process the peak (`voice_peak_dbfs`) and the WAV
samples can differ by about 1 to 2 dB between decodes, and the other level readings by about 0.1 dB; a fresh process
reproduces them exactly. The bit-field values are exact. The tests compare bit for bit with `/usr/bin/c2dec` in a fresh process and by 20 ms level in
process.

## Storage

`fsk4.json` holds `{keyups: {n: light result}, skipped: {n: reason}}`. The light result keeps `values`, `units` and
`notes` (under 2.5 KB) and points at `fsk4/k{nn}.json`, which holds the whole result (about 120 KB: the table, the
series and the density). `GET .../keyups/{n}` returns the whole result in place of the light one. The decoded
voice's WAV sits beside it as `fsk4/k{nn}-voice.wav` (written by the analysis, so a revision never changes). An exception inside
`fsk4` is an error result for that key-up only.

## Fixtures and known answers

Tests pin the numbers below (tight tolerances where this implementation measured them, the planner's looser ones as
a second check). All through the worker's own path.

| Capture | Measured |
| --- | --- |
| Real D890 take 3, key-ups 1 to 5 (closed-eye bursts, 5 % clipped) | eye SNR 2.6 to 3.1 dB, open 0.02, `decisions_reliable` false, no M17 frames, no `h_*` values |
| Real D890 take 3, key-up 6 (T5, 1.38 s) | preamble, RMS 1268, matched 1477 Hz (called `4fsk` before the tone test was made sufficient) |
| Synthetic ideal lab burst (`m17_lab_capture`, 240 kS/s) | matched 2402 / 803 Hz, ratio 0.334, eye open 0.98 (raw 0.34, alpha 0.2 0.84), eye SNR 40 dB, MM9PDY to @ALL, CRC ok, 50 frames, `ber_est` 0 of 13,424 bits, H(f) flat within 0.1 dB to 3 kHz |
| Synthetic ideal preamble | raw peak 3490, raw RMS 2408, matched 2412 Hz |
| Synthetic lossy burst (3 kHz low-pass, 30 Hz high-pass) | matched 2274 / 741 Hz, eye open 0.25, 49 frames, `ber_est` 0.0098, H(f) -2.9 dB at 35 Hz, -0.4 dB at 2400 Hz, -2.9 dB at 3 kHz |
| Real `m17-154528` (clipped, overloaded dongle) | matched 2105 / 532 Hz, ratio 0.253, eye open 0.31, SNR 7.2 dB, 77 frames, `ber_est` 0.0041, H(f) -19.3 dB at 3 kHz |
| Real `m17-155000` (clean, MM9PDY to ECHO) | matched 2065 / 731 Hz, ratio 0.354, raw eye 0.55 wider than matched 0.38, 79 frames, `ber_est` 0 |
| Generic `fsk4_burst` at `outer_hz` 1944 | matched 1944 / 648 Hz, ratio 0.333 |
| Synthetic DMR over (`dmr_voice(8)`, 4 s) | 50 bursts, colour code 1, group call 2357910 to 9 from the header, `ber_est` 0 of 2,832 bits, eye open 0.94 through alpha 0.2 (0.86 through alpha 0.5), outer 1946 / inner 650 Hz, `symbol_rate_hz` 4800.00 |
| Real DM-32UV DMR slices `dmr-silent-short` and `dmr-speech-short` (1.5 s of an over each) | 25 bursts (3 LC headers, 4 superframes), colour code 1, group call 2357910 to talkgroup 9; silent: eye open 0.14, `ber_est` 1.2 %; speech: eye open 0.08, `ber_est` 2.1 %; the radio's embedded LC rotation (talker alias, GPS) and non-Null burst F are in them |
| Voice of `m17-154528` and `m17-155000` (healthy) | 74 frames with 4 missing and 78 with none; RMS -19.2 dBFS, 12 to 14 % under 300 Hz, energy median 23, first LSP pinned in 0 % of frames, no flag |
| Voice of `dm32-fault-short` (the faulty DM-32UV) | RMS -40.4 dBFS, 96 % under 300 Hz, energy median 2, first LSP pinned in 95 % of frames, `voice_quiet` and `voice_bass_heavy` set; eye and BER perfect |

The two DMR slices are 0.5 s of leading noise and the first 1.5 s of a silent and a speaking over of the owner's DM-32UV run `dmr-voice/20261129-205703-free` (gzipped, about 0.3 MB each, cut read-only by `make_dmr_fixtures.py`). That run is a trial build with a poor DMR signal, and the slices pin what it reads, not what a healthy radio reads.

`m17-154528` is a regression fixture, not a reference radio: about 20 % of the whole capture's samples are clipped. The
real fixtures are `tests/fixtures/iq/m17-154528.*` and `m17-155000.*`, cut by `make_fixtures.py`, `dm32-fault-short` (0.48 s of noise and the first 1.1 s of the burst of the owner's faulty DM-32UV run, gzipped, 0.28 MB, cut by `make_dm32_fault_fixture.py`), and two gzipped slices of the D890 take-3 run (`d890-take3-t5`, `d890-take3-burst`, together about 0.56 MB), cut by `make_take3_fixtures.py`. Each trim keeps more
than 20 % quiet windows (the detector's floor is the 20th percentile of window power). The synthetic transmitter
(`workbench.sdk.synthetic.fsk4_burst` and `m17_lab_capture`) takes a lab burst table as an argument;
`tests/fixtures/m17/lab-burst.npz` holds the D890 lab tables as a test input only.

## Bounds

| Bound | Measured |
| --- | --- |
| A skipped key-up (4 s voice) | about 5 ms |
| An analysed key-up | 0.22 s per second of key-up on the real fixtures (1.18 s for 5.3 s), 0.51 s per second on a 10 s synthetic burst |
| Decoded voice | about 12 ms per key-up (Codec 2 decode 5 s of audio, bit fields 0.2 ms), about 30 ms at the 10 s cap: under 2 % of the key-up's analysis time |
| Cap | nothing reads more than 10 s of a key-up (gate, eyes, decode, H(f)); a note says so |
| Memory (tracemalloc peak) | 166 MB for a 10 s burst at 240 kS/s; 67 MB for a 12 s burst at 1.024 MS/s with the cap at 2 s; 59 MB for 120 key-ups of 0.3 s |
| Files | light results (no `units`) about 2 KB with a decoded voice (1.5 KB without), worst case under 2.5 KB; whole results about 120 KB |
| 1.024 MS/s | values run a little low (KeyAudio decimation): lab burst outer 2394 against 2402 Hz, eye open 0.94, preamble matched 2393 against 2412 Hz; tests allow 3 % (0.06 on the opening) |
| Clock error | an eye stays above 0.9 open over a 10 s burst at +-10 and +40 ppm |

The convolutions use FFT filtering, the first level fit a stride-7 subsample, and the symbol-phase search at most the
first 12,000 symbols. There is no progress silence over a view's work: a progress line goes out after each stage, far
inside the lane's three-minute stall limit.

The Inspector draws the eyes, levels, M17 or DMR decode and H(f): see [the eye card](../results-review/eye-panel.md).
For a DMR key-up the card shows a DMR block (the call and its source, the burst counts, the embedded LC, the FEC BER and
the line "Voice not decoded: DMR voice is AMBE+2, which the workbench does not decode", or the Decoded voice row when the owner's decoder is set) in place of the M17 lines, the
mode chip reads "4FSK 4800 Bd · DMR bursts", and the results list's Decode cell reads "DMR 2357910 → TG 9 · CC 1". The
summary row's `eye` carries the values those need (`dmr_sync_found`, `dmr_call`, `dmr_src`, `dmr_dst`,
`dmr_colour_code`, `dmr_lc_ok`, `matched_view`). To grade a DMR key-up in a project see
[writing a project](../../guide/writing-a-project.md#grading-dmr).

## Known gaps

- 4800 Bd only; NXDN48 (2400 Bd) is measured by [nxdn](nxdn.md), not here.
- A DMR key-up under 0.29 s stays skipped (a lone CSBK pair is 0.23 s).
- The DMR decode is direct-mode and continuous Tier I/II only as far as the committed captures go: MS-sourced SYNCs
  from real radios, all four SYNC families and continuous mode on synthetic overs. No real capture has a private call, a
  colour code other than 1 or TDMA direct slot SYNCs, so those paths are checked against the spec and synthetic overs
  only. (The CRC-CCITT check of a CSBK passed on five real CSBK bursts of a D890 capture, which is too big to
  commit.)
- H(f) is not measured on a bursty key-up. The DMR BER excludes the vocoder bits and reads low on a bad link.
- Talker alias and GPS in the embedded LC are counted, not read.
- A superframe whose voice SYNC (burst A) is not found is 18 erasure records in the frames file even when its bursts B to F would decode: B to F are only looked for after a found A.
- A continuous DMR key-up (a burst every 30 ms) gets no frames file: two logical channels can interleave there, and a note says so.
- The workbench does not decode the DMR voice frames itself: an AMBE+2 decoder is outside it. It runs the owner's own decoder when one is set (see [Decoded voice](#decoded-voice)); with none set the voice is not decoded.
- No classification of transmit shaping, and no occupied bandwidth.
- The gate is one number (eye SNR 6 dB), chosen from synthetic channels and two real captures; a path that closes the eye
  in a way not tried (heavy noise, multipath) is not covered. Compare and the results list mark the figures
  ("(unreliable)", "closed eye") but do not hide them.
- The gate is self-referential: it reads the eye SNR against the analyser's own decisions. An unscrambled burst of about
  90 % outer symbols through a 2.2 kHz low-pass passes at 7.5 dB with 48 % of its symbols wrong. M17 is scrambled, so
  this is unlikely there.
- The gate can trip on the start of a clean real burst. The first 1.5 s of the clean `m17-155000` burst (a transmitter
  start-up) has a poor eye: a 1.1 s slice from the burst start reads eye SNR -0.5 dB (flagged) while the whole 3.8 s
  key-up reads 8.8 and the middle of the burst 12 dB. The fixtures `m17-154528-short` (13.5 dB) and `m17-155000-short`
  (12 dB) are cut from the settled part. A short key-up that is mostly start-up can be flagged unreliable.
- A revision made by fsk4 1.0.0 has no `decisions_reliable`, which means unknown, not reliable. The owner's existing
  analysis revisions still show H(f) unflagged until Re-analyse.
- No BER against a known transmitted vector (a project analyser, once project analysers run).
- The decoded voice covers the first 10 s of a key-up. A signed stream's authentication and signature frames are left
  out (both layouts read the Signed Stream bit), but no signed stream has been captured to try it.
- Codec 2's random phase is process-wide (see above): unvoiced samples of the same frames differ between decodes in one
  process.
- The voice-quality lines (-30 dBFS, 0.5, 14, 0.8) are a starting point from two healthy transmitters and one faulty
  one. The faulty radio's whole 5.4 s run read -38.9 dBFS, 95 % under 300 Hz, energy median 8 and the first LSP pinned in
  98 % of frames; its fixture is the first 1.1 s, which reads a little worse (energy median 2).
- `c2_energy_median` and `c2_lsp1_min_share` are 3200 only (null at 1600); the c2fx spec covers 3200 only.
- The decoded voice has no playhead on the Inspector's lanes: the player in the Eye card is separate from the clip player (each
  pauses the other).
- The MP3 needs the system libmp3lame; there is no fallback encoder.
- The MP3 is made at analysis time, so installing LAME later leaves earlier revisions without one until the run is
  re-analysed.
- An M17 transmission in clipped, noisy or drifting conditions may decode partly or not at all; `ber_est` then
  under-reads (it is a lower bound, see above).
