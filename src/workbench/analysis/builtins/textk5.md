# K5 TEXT

Reads K5 messages and checks CRC-16. This mode is off unless a project enables it; Analyse as can request it on a key-up. `rates` defaults to 450 and 1200 Bd. Only the first 20 seconds are searched. If the usual scrambler seed fails, the analyser tries other seeds and reports a successful alternate. See [TEXT analysis](../../../../docs/features/analysis/text.md).

Since 1.1.0 the first packet's two-level eye is kept: `density` views `raw` and `decoder` (the half-bit mean the decoder slices on), a `histogram` series and the values `textk5_eye_snr_db`, `textk5_eye_open`, `textk5_level_low_hz`, `textk5_level_high_hz`, `textk5_decisions_reliable` and `textk5_decisions_reason` (unreliable under 6 dB eye SNR). The packet table is unchanged.
