# 5RM TEXT

Reads 5RM messages and clear AES TEXT headers. This mode is off unless a project enables it; Analyse as can request it on a key-up. `rates` defaults to 450 and 1200 Bd. Only the first 20 seconds are searched.

The 8-bit check can pass damaged data. An OK packet is weak when its margin is low, sync has errors or a fine rate search was needed; weak results are not green. AES TEXT is never decrypted and its text and raw bytes are withheld. See [TEXT analysis](../../../../docs/features/analysis/text.md).

Since 1.1.0 the first packet's two-level eye is kept: `density` views `raw` and `decoder` (the half-bit mean the decoder slices on), a `histogram` series and the values `text5rm_eye_snr_db`, `text5rm_eye_open`, `text5rm_level_low_hz`, `text5rm_level_high_hz`, `text5rm_decisions_reliable` and `text5rm_decisions_reason` (unreliable under 6 dB eye SNR). The packet table is unchanged.
