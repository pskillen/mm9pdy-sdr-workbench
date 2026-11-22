# fsk4: 4-level FSK eyes, levels and M17 decode

The built-in `fsk4` analyser (key-up scope) measures a transmission that looks like **4-level FSK at 4800 symbols/s**:
M17, DMR and NXDN96. It reports the carrier offset and symbol clock, three **eyes** (raw discriminator, matched RRC
alpha 0.5, RRC alpha 0.2) stored as 2-D density data, the outer and inner deviation and their ratio, a symbol
histogram, eye SNR and opening, an **M17 decode** with the decoder's own bit error estimate, and the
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
2. **Front end.** The carrier is found by its spectral centroid within +-6 kHz, mixed to zero, brought to 192 kS/s
   (40 samples per symbol), low-passed at 9 kHz and discriminated, with the median removed. The untrimmed signal feeds
   the M17 decode (the link setup frame sits 40 to 80 ms in); 50 ms is trimmed off each end for every eye statistic.
3. **Three views.** The **raw** discriminator, a **matched** unit-energy root-raised-cosine filter (alpha 0.5, the M17
   pulse) and an alpha 0.2 filter. Each gets four levels (1-D k-means), the symbol phase that fits them best (followed through the key-up by a straight line through the best phase of each half second, measured on the matched view, so a clock tens of ppm off 4800 Bd keeps the eye open; a note appears when the rate reads more than 0.1 Hz off), the outer
   and inner deviation, the ratio, the eye SNR and the worst eye opening.
4. **Mode.** If under 10 % of the matched symbols sit near zero (`inner_share`), the key-up is the **preamble**
   (alternating +3, -3); otherwise it is **4fsk**.
5. **M17 decode.** `dsp/m17.py` on the untrimmed signal: link setup frame sync, callsigns, CRC, frame counts, and
   `ber_est`.
6. **H(f)** (4fsk mode, 0.4 s or more). The matched view decides the symbols, the ideal M17 baseband is rebuilt from
   them, and the transfer function is estimated at 48 kHz (4096-point segments), normalised at 1 kHz.
7. **Density.** One 96 by 80 histogram per view of every trace of 2 symbols (symbol instant at x = 0), from -R to +R
   hertz, with R at least 3600 and 1.5 times the raw view's outer level, rounded up to 100. Counted in blocks, so the
   traces are never all in memory at once. The page applies its own log scale.

## Why the matched view is the headline

Deviation is read through a **unit-energy matched RRC** (alpha 0.5), scaled so an ideal M17 signal reads **+-2400 Hz
outer and +-800 Hz inner**. The raw discriminator reads about +-2576 / +-865 on the same ideal signal, because the RRC
pulse overshoots between symbols. A transmitter that shapes for a plain discriminator shows a raw eye that opens wider
than the matched one (the M17 capture `m17-155000` does). The alpha 0.2 view and the three openings are kept side by
side (`eye_open_raw`, `eye_open`, `eye_open_rrc02`) ; `fsk4` does not classify transmit shaping.

## Reading the preamble (T5)

The M17 preamble is +3, -3 alternating symbols: after the RRC filter it is a near-pure 2400 Hz tone. At the correct
+-2400 Hz outer deviation it **peaks at about +-3.4 kHz raw** (the square root of 2 times 2400) and reads **about 2400
Hz as RMS or through the matched filter**. Judge the outer level from the RMS or matched figure, never from the raw
peak: a 3.4 kHz raw peak on the preamble is correct, not 40 % over.

On the synthetic preamble at +-2400 Hz the analyser reads raw peak 3490 Hz, raw RMS 2408 Hz and matched 2412 Hz. The
`levels` analyser on the same key-up reads `peak_dev_hz` 3479. A key-up in preamble mode must be a tone (at least 80 % of its power within 150 Hz of 2400 Hz); a two-level 4800 Bd signal is skipped as "two-level or unknown 4800 Bd signal". A steady 2400 Hz audio tone passes the gate with a strong 4800 Hz line (the squared tone's second harmonic) and reads as a preamble, by design. Under `protocol: auto` a preamble gets no protocol (it has no frame to decode), so set the project's `protocol` (for example `m17`) to get `outer_vs_nominal_pct`. In preamble mode there are no eyes, ratio or H(f), and `outer_hz` repeats the matched level.

## Values

See the sidecar for the list. Summary: always `mode`, `symbol_rate_hz`, `symbol_line`, `carrier_offset_hz`,
`inner_share`, `symbols`, `analysed_s`, `outer_hz`; in 4fsk mode `inner_hz`, `ratio`, `eye_snr_db`, `eye_open`,
`eye_open_raw`, `eye_open_rrc02`; in preamble mode `preamble_raw_peak_hz`, `preamble_raw_rms_hz`,
`preamble_matched_hz`; `protocol` with `nominal_outer_hz`, `nominal_inner_hz` and the signed percentage differences;
`m17_*` for the decode with `ber_est`, `ber_bits` and `ber_frames`; `h_*` for H(f). Series: `histogram`, `response`, `coherence`
(x-y). `table`: one row per view. `density`: `raw`, `rrc0.5`, `rrc0.2`. Values are scalars or short strings.

**The protocol** is the project's `analysers.fsk4.options.protocol` (`auto`, `m17`, `dmr`, `nxdn96`; see the
[project format](../../reference/project-format.md)); `auto` resolves to `m17` when the decode found a sync and to
none otherwise, and with none the nominal comparison is left out and a note says so.

**`ber_est` is a lower bound**: the sum of the decoder's Viterbi path errors (the fewest errors that explain each frame) over the coded bits of the link setup, stream and packet frames it found, before error correction. Frames the decoder drops (stream frames with 15 or more corrected bits, a link setup frame whose CRC fails, frames it cannot sync) leave no trace, so a poor link under-reads. `ber_frames` is how many frames it covers and `ber_bits` how many bits; a result note says when that is under 80 % of `m17_frames_expected` or under 2000 bits ("BER covers N of M frames; the true rate is higher"). A 0.0 over one frame is not a perfect link.

**H(f)** is measured against ideal M17 RRC: a transmitter that shapes its symbols differently shows that shaping here
as response.

## Storage

`fsk4.json` holds `{keyups: {n: light result}, skipped: {n: reason}}`. The light result keeps `values`, `units` and
`notes` (under 2 KB) and points at `fsk4/k{nn}.json`, which holds the whole result (about 120 KB: the table, the
series and the density). `GET .../keyups/{n}` returns the whole result in place of the light one. An exception inside
`fsk4` is an error result for that key-up only.

## Fixtures and known answers

Tests pin the numbers below (tight tolerances where this implementation measured them, the planner's looser ones as
a second check). All through the worker's own path.

| Capture | Measured |
| --- | --- |
| Synthetic ideal lab burst (`m17_lab_capture`, 240 kS/s) | matched 2402 / 803 Hz, ratio 0.334, eye open 0.98 (raw 0.34, alpha 0.2 0.84), eye SNR 40 dB, MM9PDY to @ALL, CRC ok, 50 frames, `ber_est` 0 of 13,424 bits, H(f) flat within 0.1 dB to 3 kHz |
| Synthetic ideal preamble | raw peak 3490, raw RMS 2408, matched 2412 Hz |
| Synthetic lossy burst (3 kHz low-pass, 30 Hz high-pass) | matched 2274 / 741 Hz, eye open 0.25, 49 frames, `ber_est` 0.0098, H(f) -2.9 dB at 35 Hz, -0.4 dB at 2400 Hz, -2.9 dB at 3 kHz |
| Real `m17-154528` (clipped, overloaded dongle) | matched 2105 / 532 Hz, ratio 0.253, eye open 0.31, SNR 7.2 dB, 77 frames, `ber_est` 0.0041, H(f) -19.3 dB at 3 kHz |
| Real `m17-155000` (clean, MM9PDY to ECHO) | matched 2065 / 731 Hz, ratio 0.354, raw eye 0.55 wider than matched 0.38, 79 frames, `ber_est` 0 |
| Generic `fsk4_burst` at `outer_hz` 1944 | matched 1944 / 648 Hz, ratio 0.333 |

`m17-154528` is a regression fixture, not a reference radio: about 20 % of the whole capture's samples are clipped. The
real fixtures are `tests/fixtures/iq/m17-154528.*` and `m17-155000.*`, cut by `make_fixtures.py`. Each trim keeps more
than 20 % quiet windows (the detector's floor is the 20th percentile of window power). The synthetic transmitter
(`workbench.sdk.synthetic.fsk4_burst` and `m17_lab_capture`) takes a lab burst table as an argument;
`tests/fixtures/m17/lab-burst.npz` holds the D890 lab tables as a test input only.

## Bounds

| Bound | Measured |
| --- | --- |
| A skipped key-up (4 s voice) | about 5 ms |
| An analysed key-up | 0.22 s per second of key-up on the real fixtures (1.18 s for 5.3 s), 0.51 s per second on a 10 s synthetic burst |
| Cap | nothing reads more than 10 s of a key-up (gate, eyes, decode, H(f)); a note says so |
| Memory (tracemalloc peak) | 166 MB for a 10 s burst at 240 kS/s; 67 MB for a 12 s burst at 1.024 MS/s with the cap at 2 s; 59 MB for 120 key-ups of 0.3 s |
| Files | light results (no `units`) about 1.5 KB, worst case under 1.85 KB; whole results about 120 KB |
| 1.024 MS/s | values run a little low (KeyAudio decimation): lab burst outer 2394 against 2402 Hz, eye open 0.94, preamble matched 2393 against 2412 Hz; tests allow 3 % (0.06 on the opening) |
| Clock error | an eye stays above 0.9 open over a 10 s burst at +-10 and +40 ppm |

The convolutions use FFT filtering, the first level fit a stride-7 subsample, and the symbol-phase search at most the
first 12,000 symbols. There is no progress silence over a view's work: a progress line goes out after each stage, far
inside the lane's three-minute stall limit.

The Inspector draws the eyes, levels, M17 decode and H(f): see [the eye card](../results-review/eye-panel.md).

## Known gaps

- 4800 Bd only; NXDN48 (2400 Bd) is not measured.
- DMR bursts are not split in time, so a DMR eye is smeared by the gaps between bursts.
- No classification of transmit shaping, and no occupied bandwidth.
- No BER against a known transmitted vector (a project analyser, once project analysers run).
- An M17 transmission in clipped, noisy or drifting conditions may decode partly or not at all; `ber_est` then
  under-reads (it is a lower bound, see above).
