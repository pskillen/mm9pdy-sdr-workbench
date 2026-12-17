# fsk4 four-level FSK measurements

The built-in `fsk4` analyser measures the eye, deviation, preamble and FM path response of a generic
four-level FSK key-up at **4800 symbols/s** (M17's rate) or **2400 symbols/s** (the 6.25 kHz rate of NXDN48 and
dPMR). It provides the shared measurements used by [DMR](dmr.md), [M17](m17.md), [P25](p25.md) and
[NXDN](nxdn.md), which each have their own gates and result files (they keep their own 4800 Bd or NXDN gates; only
the generic analyser takes 2400 Bd). The workbench has no dPMR analyser, so this is its only measurement of dPMR.
See [revision compatibility](mode-migration.md) for past combined results.

## Pipeline

1. **Gate.** The first 10 s of the key-up's 48 kHz discriminator need their strongest clock line within 48 Hz of
   **2400 or 4800 Hz**. The line must stand at least 10 times above the spectrum median and the key-up must be
   about 0.3 s or longer. A 2400 Hz line with a 1200 Hz line over half its height is the harmonic of a 1200 Bd
   two-level clock (the 5RM, K5 and other 2FSK text), not 4FSK, and is skipped. `fsk4.json` records the reason for
   any skipped key-up, such as "no 2400 or 4800 Bd symbol clock (strongest line 5658 Hz)". The M17 preamble (a 2400 Hz
   tone at 4800 Bd) has its strongest line at 4800 Hz and so still reads as a preamble, never as 2400 Bd symbols.
2. **Front end.** The analyser centres the carrier, resamples to 192 kS/s and measures the discriminator after
   a 9 kHz low-pass filter. It removes the median and trims 50 ms from each end for the eye.
3. **Three views.** The raw discriminator and two root-raised-cosine filters (α 0.5 and α 0.2) each supply
   four fitted levels, the deviation ratio, the eye SNR and the eye opening. The headline view is α 0.5 at
   4800 Bd and **α 0.2** at 2400 Bd (`matched_view`); the three views stay the same at both rates, because α 0.5
   is still a useful comparison with a wider filter. At 2400 Bd a symbol is 80 samples, not 40, and the result says
   `baud: 2400`, `protocol: "nxdn48"` (shown as "NXDN48/dPMR") and the nominal ±1050 / ±350 Hz with the percentages
   against them. The fit follows clock drift through the key-up and adds a note when the reading is over 0.1 Hz off
   the rate. `symbol_rate_hz` is the measured rate ("reads 2399.80 Hz, not 2400"); it is left out when the clock line
   is under the gate (see Analyze as NXDN below), since a line that weak is not a reading of the rate.
4. **Mode.** A steady 2400 Hz tone goes through the preamble path. Other signals with fewer than 10% inner
   symbols are skipped. At 2400 Bd a key-up whose eye SNR is under 6 dB and whose inner share falls outside
   25–75 % is skipped as "two-level or unknown 2400 Bd signal" (a 2FSK burst at 2400 Bd), unless Analyse as forces
   the analyser. The remaining signals are measured as four-level data.
5. **H(f).** At 0.4 s or longer, the analyser rebuilds the ideal α 0.5 signal (α 0.2 at 2400 Bd) from its symbol
   decisions, estimates the transfer function at 48 kHz and normalises at 1 kHz. The response includes any
   difference in transmit pulse shaping. At 4800 Bd it spans 5 Hz to 4 kHz; at 2400 Bd only **5 Hz to 1.4 kHz**,
   the band the signal fills (2400 × 1.2 / 2 = 1440 Hz), so `h_db_2400hz` and `h_db_3000hz` are left out and the
   caveat says "measured against ideal NXDN48/dPMR RRC". The result includes a 60-bin histogram of the matched
   symbol samples.
6. **Density.** Each view has 80 time bins over two symbols and 96 level bins. The level range is at least
   ±3600 Hz (±1800 Hz at 2400 Bd) and extends to 1.5 times the raw outer level, rounded up to 100 Hz. The page draws
   the counts on a log scale.

## Analyze as NXDN

A weak NXDN48 key-up can still miss the clock gate after a second check through a 5 kHz low-pass filter. Choosing
**Analyse as: NXDN** on a key-up measures `fsk4` in Expect as well as `nxdn`, in both the full run and the one
key-up revision (the Analyse as list does not offer fsk4 itself). In Expect the gate does not stop the measurement: the
stronger of the 2400 Bd and 4800 Bd lines, relative to the spectrum median, sets the rate, a note says what the
clock check reported, and a signal that is not four-level still gets a result carrying only its clock and eye SNR.
Clearing the choice returns `fsk4` to its gate.

## The 2400 Bd headline and the NXDN card

The 2400 Bd headline reads through a plain root-raised-cosine filter with α 0.2. The [NXDN card](nxdn.md) reads
through the NXDN receive filter, so the two can disagree on one key-up. A transmitter that follows NXDN's spec
shaping reads about 13 % low on the headline (870 Hz against 1006 Hz through the NXDN filter on one D890 key-up),
with a smaller eye; a transmitter that uses a plain RRC pulse reads at its true level. For a spec-shaped NXDN48
transmitter the NXDN card is the reference and this headline is a measurement through one fixed filter.

The generic card also shows [corrected levels and opening](pulse-checks.md) beside the plain
headline. This comparison alone cannot establish the transmitter’s pulse shape.

## Reliability on a closed eye

H(f), the fitted outer and inner levels and the ratio all start from the symbols the matched view **decided**. On a
closed eye those decisions are wrong too often and the figures describe the wrong symbols. On the first real bench
project (the D890 M17 take 3, five closed-eye bursts) 47 % of the symbols were wrong against the transmitted table; the
analyser read outer 1450 Hz for a true 2400, and H(f) -3 dB at 300 Hz where the true path was -15 dB.

The gate is the **matched eye SNR**: `eye_snr_db` under **6 dB** (`MIN_DECISION_SNR_DB`) sets `decisions_reliable` false
and `decisions_reason` to a plain sentence, which is also a note. Then:

- H(f) gives no `h_*` values; the `response` series stays but carries `"unreliable": true` so a page can draw it greyed.
- The mode analysers omit their percentages against nominal.
- `outer_hz`, `inner_hz`, `ratio` and the table's fitted levels are still reported (they say how the eye looks) but are
  **not measurements**. The card strikes them through; `keyups.csv` has `fsk4_decisions_reliable`.
- The [M17 decode](m17.md) and its BER estimate use a separate sync and decoding path.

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
`levels` analyser on the same key-up reads `peak_dev_hz` 3479. A key-up is a preamble when it is a tone (at least 80 % of its power within 150 Hz of 2400 Hz); the tone test is enough on its own. A two-level 4800 Bd signal that is not a tone is skipped as "two-level or unknown 4800 Bd signal". On the real take-3 key-up 6 (1.38 s, peak 2398 to 2402 Hz) the preamble reads RMS 1268 and matched 1477 Hz against a transmitted 2400: that radio's audio path sags a 2.4 kHz tone to 0.62. A steady 2400 Hz audio tone passes the gate with a strong 4800 Hz line (the squared tone's second harmonic) and reads as a preamble, by design. Set `analysers.m17.mode` to `expect` to compare the preamble with M17's nominal outer deviation. In preamble mode there are no eyes, ratio or H(f), and `outer_hz` repeats the matched level.

## Storage

`fsk4.json` stores the light results and skipped reasons. The complete results in `fsk4/kNN.json`
supply the Inspector's [Eye card](../results-review/eye-panel.md) with the figures table, series and density plots.
See the analyser catalog for the emitted value keys.

## Bounds

| Bound | Measured |
| --- | --- |
| A skipped key-up (4 s voice) | about 5 ms |
| An analysed key-up | 0.22 s per second of key-up on the real fixtures (1.18 s for 5.3 s), 0.51 s per second on a 10 s synthetic burst |
| Cap | nothing reads more than 10 s of a key-up (gate, eyes, H(f)); a note says so |
| Memory (tracemalloc peak) | 166 MB for a 10 s burst at 240 kS/s; 67 MB for a 12 s burst at 1.024 MS/s with the cap at 2 s; 59 MB for 120 key-ups of 0.3 s |
| Files | light results omit `units`, whole results include them; whole results about 120 KB |
| 1.024 MS/s | values run a little low (KeyAudio decimation): lab burst outer 2394 against 2402 Hz, eye open 0.94, preamble matched 2393 against 2412 Hz; tests allow 3 % (0.06 on the opening) |
| Clock error | an eye stays above 0.9 open over a 10 s burst at +-10 and +40 ppm |

The convolutions use FFT filtering, the first level fit a stride-7 subsample, and the symbol-phase search at most the
first 12,000 symbols. There is no progress silence over a view's work: a progress line goes out after each stage, far
inside the lane's three-minute stall limit.

## Known gaps

- The analyser measures the 2400 and 4800 Bd clocks. The dedicated [NXDN analyser](nxdn.md) measures NXDN48 and
  NXDN96. Its receive filter can recover a weak clock when the generic gate skips the signal. Choose
  **Analyse as → NXDN** to request the generic eye as well.
- Other symbol rates (for example 1200 Bd or 3200 Bd) are not measured.
- The plots can show differences in pulse shaping. They provide no transmit-shaping classification or occupied bandwidth.
- The 6 dB reliability rule uses the decisions the analyser made. A highly unbalanced symbol distribution can
  pass the rule with substantial symbol errors. Compare and the results list flag results under the threshold.
