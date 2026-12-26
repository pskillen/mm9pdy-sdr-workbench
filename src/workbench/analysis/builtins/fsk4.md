# fsk4 2.2.0

Key-up scope. Measures the eye, deviation, preamble and FM path response H(f) of a generic four-level FSK signal
at 4800 symbols/s, or at 2400 symbols/s (NXDN48 and dPMR). There are no project options. [DMR](dmr.md) and [M17](m17.md) have their own decode, nominal
deviation and voice results. Historical revisions keep the original combined fsk4 results.

## Gate and views

The gate needs about 0.3 s of signal and a strongest clock line within 48 Hz of 4800 or 2400 Hz at least 10 times
above the spectrum median. A 2400 Hz line that is the harmonic of a 1200 Bd clock (two-level text) is skipped. At 2400 Bd, a key-up with eye SNR under 6 dB and an inner share outside 25–75 % is skipped as a two-level
or unknown signal, unless it is forced. The first 10 s of a long key-up are analysed. A skipped key-up is listed with its reason in
`fsk4.json`.

The carrier is centred and brought to 192 kS/s. The analyser fits four levels and an eye on the raw discriminator
and on alpha 0.5 and alpha 0.2 root-raised-cosine views. Alpha 0.5 supplies the headline eye and level readings
at 4800 Bd; alpha 0.2 at 2400 Bd, where the result also carries `protocol` `nxdn48` and the nominal ±1050 / ±350 Hz.
`baud` says which rate was measured. The fit follows symbol clock drift through the key-up. A note appears when the
measured clock is more than 0.1 Hz off the rate. The table holds all three views (four at 2400 Bd, below). Each density covers two symbol periods with 80 time bins and 96 level bins.

When at least 80% of discriminator power falls within 150 Hz of 2400 Hz the result is a preamble. A signal with
under 10% inner symbols and without that steady tone is skipped as a two-level or unknown signal. Preamble results
give raw peak, raw RMS and matched deviation. An ideal M17 preamble at 2400 Hz outer deviation peaks near 3.4 kHz
on the raw discriminator and reads near 2400 Hz in the RMS and matched measurements.

If the raw clock fails, a 5 kHz low-pass check needs a line within 2 Hz at least 20 times
above the median. If that fails too, the key-up is read through the dPMR and NXDN48 receive filter: a 2400 Hz
line at least 10 times above the nearby spectrum, with no 1200 Bd clock under it, and then a stable four-level
grid (each level at least 10 % of the symbols, eye SNR at least 6 dB in each half) measure it at 2400 Bd.
`symbol_line_filtered` holds that filtered line and a note says the raw clock was too weak.

## The standard view at 2400 Bd

dPMR and NXDN48 send RRC alpha 0.2 times sinc and receive through RRC divided by sinc. At 2400 Bd the table has a
fourth row, `standard`, read through that receive filter, with its own density and the `histogram_standard`
series. Its figures are `shaped_outer_hz`, `shaped_inner_hz`, `shaped_ratio`, `shaped_eye_open`,
`shaped_eye_snr_db`, `shaped_decisions_reliable` and the percentages `shaped_outer_vs_nominal_pct` and
`shaped_inner_vs_nominal_pct`. The Eye card's headline is this view. `outer_hz`, `inner_hz`, `ratio`, `eye_open`,
`eye_snr_db` and `decisions_reliable` keep their meaning: the plain alpha 0.2 view (`matched_view` `rrc0.2`).

`pulse_fit` says which view has the more open eye: `standard`, `plain_rrc` (the transmitter looks off standard,
and the standard view overstates its deviation by about 17 %), or `uncertain` when the openings are within 0.03
or the better eye is under 6 dB or under 0.2 open. A more open eye compares these two pulses only.

## Reliability and H(f)

When the matched-eye SNR is under 6 dB, fitted deviation and ratio are flagged as unreliable. The response
curve also carries that flag and the scalar H(f) readings are omitted. At 2400 Bd this flag is the plain view's;
the standard view has `shaped_decisions_reliable`. With at least 0.4 s of four-level symbols
the analyser estimates H(f) against an ideal alpha 0.5 pulse shape (alpha 0.2 at 2400 Bd). The response and
coherence span 5 Hz to 4 kHz (5 Hz to 1.4 kHz at 2400 Bd, which leaves out `h_db_2400hz` and `h_db_3000hz`) and the
response is normalised at 1 kHz. Different transmitter pulse shaping contributes to this reading.
The histogram contains 60 bins of matched samples at the symbol instants.

## Analyze as NXDN

Choosing Analyse as NXDN on a key-up runs this analyser in Expect: the stronger of the 2400 and 4800 Bd
clock lines is measured even when it is under the gate, so a weak NXDN48 key-up still gets its 2400 Bd eye.

## Digital diagnostics

M17, DMR, NXDN and P25 use their own frame checks in Detect and return a skip reason when a check fails. In Expect
they try the requested mode over the bounded key-up span, including when the clock check fails. An unconfirmed
attempt has `status: "ok"` and `values.sync: false`. It includes the measured clock line and eye SNR when available,
a count when the frame or burst search ran, and notes explaining where the attempt stopped. A short span can have
only duration and notes. An attempt without confirmed sync leaves call IDs, BER and voice artifacts out. If the
search confirms sync and a later eye fit fails, the diagnostic carries `values.sync: true` and the confirmed count.
