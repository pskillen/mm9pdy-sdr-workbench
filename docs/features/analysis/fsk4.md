# fsk4 four-level FSK measurements

The built-in `fsk4` analyser measures the eye, deviation, preamble and FM path response of a generic
four-level FSK key-up at **4800 symbols/s** (M17's rate) or **2400 symbols/s** (the 6.25 kHz rate of NXDN48 and
dPMR). It provides the shared measurements used by [DMR](dmr.md), [M17](m17.md), [P25](p25.md) and
[NXDN](nxdn.md), which each have their own gates and result files (they keep their own 4800 Bd or NXDN gates; only
the generic analyser takes 2400 Bd). At 2400 Bd it judges the key-up against the **standard** dPMR and NXDN48
pulse and says so when a plain pulse fits better. dPMR has its own analyser, [dpmr](dpmr.md), which reads the frames,
IDs and voice of a dPMR key-up through the standard filter; this one measures the pulse and deviation of any
2400 Bd key-up, dPMR included, without decoding it.
See [revision compatibility](mode-migration.md) for past combined results.

## Pipeline

1. **Gate.** The first 10 s of the key-up's 48 kHz discriminator need their strongest clock line within 48 Hz of
   **2400 or 4800 Hz**. The line must stand at least 10 times above the spectrum median and the key-up must be
   about 0.3 s or longer. A 2400 Hz line with a 1200 Hz line over half its height is the harmonic of a 1200 Bd
   two-level clock (the 5RM, K5 and other 2FSK text), not 4FSK, and is skipped. `fsk4.json` records the reason for
   any skipped key-up, such as "no 2400 or 4800 Bd symbol clock (strongest line 5658 Hz)". The M17 preamble (a 2400 Hz
   tone at 4800 Bd) has its strongest line at 4800 Hz and so still reads as a preamble, never as 2400 Bd symbols.
   A key-up that fails this raw check gets one more look through the receive filter: see
   [A weak 2400 Bd clock](#a-weak-2400-bd-clock).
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
   At 2400 Bd a fourth view, **standard**, reads through the dPMR and NXDN48 receive filter and supplies the card's
   headline: see [The 2400 Bd standard view](#the-2400-bd-standard-view).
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

## The 2400 Bd standard view

dPMR and NXDN48 send the same pulse: α 0.2 root-raised cosine times sinc on transmit, and the same root-raised
cosine divided by sinc in the receiver ([pulse checks](pulse-checks.md) has the references). At 2400 Bd the
analyser reads the key-up through both receive filters:

| View | Filter | Stored as |
| --- | --- | --- |
| `standard` | RRC α 0.2 divided by sinc: the dPMR and NXDN48 receive filter, the same taps the [NXDN analyser](nxdn.md) uses | `shaped_outer_hz`, `shaped_inner_hz`, `shaped_ratio`, `shaped_eye_open`, `shaped_eye_snr_db`, `shaped_decisions_reliable`, `shaped_outer_vs_nominal_pct`, `shaped_inner_vs_nominal_pct`, the table's `standard` row, its density and the `histogram_standard` series |
| `rrc0.2` | plain RRC α 0.2 | `outer_hz`, `inner_hz`, `ratio`, `eye_open`, `eye_snr_db`, `decisions_reliable`, `outer_vs_nominal_pct`, `inner_vs_nominal_pct`; `matched_view` stays `rrc0.2` |

**The stored names keep their meaning.** `outer_hz` and the other unprefixed values are still the plain RRC
reading, as they were before the standard view was added, so a stored revision, a project rule and a spreadsheet
read the same number as before. The Eye card, the results list and Compare take their headline from the
`shaped_*` values.

**Which pulse fits** is `pulse_fit`, by the same rule the NXDN analyser uses for its own card
(`workbench.analysis.pulse.fit`):

| `pulse_fit` | When | What the card says |
| --- | --- | --- |
| `standard` | the standard eye is more open by over 0.03 | the standard pulse fits better |
| `plain_rrc` | the plain eye is more open by over 0.03 | plain RRC fits better: this transmitter looks off standard, and the standard view overstates its deviation |
| `uncertain` | the openings are within 0.03, or the better eye is under 6 dB or under 0.2 open | can't tell which pulse this transmitter uses |

A more open eye compares two pulses only. It does not prove the transmitter uses either one. A transmitter that
follows the standard reads about 13 % low through plain RRC, with a smaller eye; a plain RRC transmitter reads
about 17 % high through the standard filter. That is why neither view is called "matched": which filter matches
depends on the radio. On the owner's two dPMR radios (run `20261225-230547-free`, nominal ±1050 Hz outer):

| Radio | Standard view | Plain RRC view | `pulse_fit` |
| --- | --- | --- | --- |
| Clean synthetic, standard pulse, 30 dB | open 0.93, 30 dB, 1044 Hz | open 0.38, 10.7 dB, 917 Hz | `standard` |
| DM-32 (key-ups 3 to 9) | open 0.36 to 0.44, 12.4 to 13.0 dB, 1053 to 1056 Hz | open 0.16 to 0.19, 8.4 to 8.6 dB, 923 to 931 Hz | `standard` |
| DM-1701 (key-ups 1 and 2) | open 0.18, 8.8 to 8.9 dB, 1158 to 1160 Hz | open 0.65 to 0.66, 16.7 dB, 991 Hz | `plain_rrc` |

The DM-32 follows the standard pulse and sits on the nominal deviation, but its eye is well short of a clean
transmitter's (0.4 open against 0.93). The DM-1701 fits plain RRC, and even through plain RRC it reads 6 % under
nominal.

Each of the two views is trusted on its own eye: `shaped_decisions_reliable` is false when the standard eye's SNR
is under 6 dB, and a note says so; `decisions_reliable` does the same for the plain view. H(f) is still measured
against the plain RRC pulse from the plain view's decisions (see Known gaps).

The [NXDN card](nxdn.md) on an NXDN48 key-up reads through the same filter over the frames it synchronised, so its
figures and the standard view's agree closely; the NXDN card remains the reference for NXDN.

## A weak 2400 Bd clock

The raw clock check looks for the symbol line in the unfiltered discriminator. A standard 2400 Bd transmitter has
a weak line there: on the DM-32 it stands 5.7 to 18 times above the median, and under 10 the key-up used to be
skipped as "no 2400 or 4800 Bd symbol clock" (key-up 3 of run `20261225-230547-free`, line 5.7).

When the raw check finds no clock, the analyser looks again through the standard receive filter:

1. **A clock through the filter.** The filtered 48 kHz discriminator's 2400 Hz line must stand at least 10 times
   above the median of the spectrum between 0.9 and 1.1 times the rate. A filtered 1200 Hz line over half its
   height is still a 1200 Bd two-level clock and is refused.
2. **A stable four-level grid.** The standard and plain views are both fitted. Either one must show all
   four levels (each holding at least 10 % of the symbols, the inner pair 25 to 75 %) and an eye SNR of at least
   6 dB in each half of the key-up.

Both steps must pass, or the key-up keeps the raw check's skip reason. A rescued key-up carries
`symbol_line_filtered` (48 on key-up 3), keeps the weak raw `symbol_line`, and a note says the raw clock was too
weak and what the filter found. The harmonic veto of step 1 of the pipeline and a failed Expect are not rescued,
and only 2400 Bd is: 4800 Bd keeps its gate exactly.

Detection against signal level, synthetic 2 s key-ups at the nominal deviation, noise measured in 12.5 kHz, six
seeds at each level:

| SNR in 12.5 kHz | Standard pulse: measured before | now | standard view (median opening, eye SNR, outer) | Plain RRC pulse: measured before | now |
| --- | --- | --- | --- | --- | --- |
| 8 dB | 0 of 6 | 0 of 6 | | 0 of 6 | 2 of 6 |
| 10 dB | 0 of 6 | 6 of 6 | 0.34, 10.8 dB, 1046 Hz | 0 of 6 | 6 of 6 |
| 12 dB | 0 of 6 | 6 of 6 | 0.49, 13.3 dB, 1044 Hz | 0 of 6 | 6 of 6 |
| 16 dB | 0 of 6 | 6 of 6 | 0.68, 17.4 dB, 1044 Hz | 0 of 6 | 6 of 6 |
| 20 dB | 0 of 6 | 6 of 6 | 0.80, 21.3 dB, 1045 Hz | 0 of 6 | 6 of 6 |
| 24 dB | 0 of 6 | 6 of 6 | 0.87, 25.1 dB, 1045 Hz | 0 of 6 | 6 of 6 |
| 26 dB | 0 of 6 | 6 of 6 | 0.89, 26.9 dB, 1045 Hz | 6 of 6 | 6 of 6 |
| 28 dB | 0 of 6 | 6 of 6 | 0.91, 28.6 dB, 1045 Hz | 6 of 6 | 6 of 6 |
| 30 dB | 4 of 6 | 6 of 6 | 0.93, 30.1 dB, 1045 Hz | 6 of 6 | 6 of 6 |

Every level between 10 and 30 dB was run in 2 dB steps and measured 6 of 6. Before this check a clean standard
transmitter was skipped below 30 dB, because its raw clock line is weak however strong the signal. Every
standard-pulse key-up read `pulse_fit` `standard` and every plain one `plain_rrc` (the standard view reads a plain
pulse at about 1227 Hz, 0.10 to 0.26 open).

The fixtures give no new detection: every FM, DMR, 2FSK and TEXT capture is still skipped by the raw check and
never reaches step 2, the NXDN48 captures (the four D890 cuts among them) pass the raw check as before, and the
4800 Bd captures read the same values.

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
| A skipped key-up (4 s voice) | about 5 ms for the raw clock checks; the receive-filter check adds about a third (17 ms to 23 ms on a loaded machine, where the test allows 50 ms) |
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
- The plots can show differences in pulse shaping. At 2400 Bd `pulse_fit` compares two pulses (standard and plain
  RRC) and no others; there is no occupied bandwidth. At 4800 Bd there is no pulse comparison.
- At 2400 Bd H(f) is measured against the plain RRC pulse from the plain view's decisions, so on a standard
  transmitter the response includes the sinc difference and the plain view's weaker decisions. It is greyed when
  the plain eye is under 6 dB, even if the standard eye is good.
- The weak-clock rescue needs a 6 dB eye in each half of the key-up, so a 2400 Bd key-up that fades out half way
  keeps its skip. Below about 10 dB in 12.5 kHz nothing is detected.
- Two-level 2400 Bd data sent through a narrow filter (a low-pass at half the symbol rate) looks four-level, and
  was already measured as 4FSK once its raw clock was strong enough. The weak-clock check now measures it at
  lower levels too (seen at 14 to 21 dB in 12.5 kHz, where it was skipped before). No fixture holds such a signal.
- Summaries stored before fsk4 2.2.0 hold no standard figures. The results list labels those cells "plain RRC:
  re-analyse" and Compare shows them in "(plain RRC)" rows, never as matched. The Eye card works the verdict out
  from the stored 2.1.x values, and shows the standard column without a picture. Re-analyse to get the standard
  figures in the list and the whole card.
- The 6 dB reliability rule uses the decisions the analyser made. A highly unbalanced symbol distribution can
  pass the rule with substantial symbol errors. Compare and the results list flag results under the threshold.
