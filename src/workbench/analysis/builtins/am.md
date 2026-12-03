# am 1.0.0

This key-up analyser measures full-carrier AM. Automatic measurement looks for a steady carrier within ±500 Hz of
the marked frequency, with voice-band energy in both sidebands and modulation mostly aligned with the carrier.
It checks short windows across the key-up and turns away signals with strong evidence of FM, a symbol clock or a
single sideband. An explicit call can measure a bare carrier and reports when there is no usable audio.

## Measurements

| Value | Meaning |
| --- | --- |
| `carrier_dbfs`, `carrier_offset_hz` | Coherent carrier amplitude relative to 127.5 IQ counts, and its frequency offset from the marked frequency. Compare levels at fixed receiver gain. |
| `positive_depth_pct`, `negative_depth_pct`, `mean_abs_depth_pct` | The 99.5th and 0.5th percentile depths and mean absolute depth, measured on the signed envelope as percentages of the fitted carrier. |
| `over_modulation` | True when the signed envelope drops below zero by more than the noise margin on three or more distinct excursions. Each excursion needs at least two samples. |
| `audio_rms_pct`, `audio_bw_hz` | Voice-band RMS as a percentage of the fitted carrier, and the frequency below which 99% of voice-band power lies. |
| `hum_share` | Fraction of 30 Hz through upper-edge modulation power below 300 Hz. |
| `audio_pause_contrast_db` | Power ratio of the loudest and quietest tenths of 20 ms voice blocks. Present with at least 20 blocks and a spread of at least 6 dB. |
| `analysed_s` | Duration used for measurements. The first 60 seconds are eligible, with 20 ms trimmed at each end and at least 250 ms left. |
| `voice_file`, `voice_seconds` | WAV basename and playback duration when the caller supplies an output folder and key-up number. |

With a bare carrier, only carrier level, offset and duration are given. Voice-band values and the WAV need usable
voice-band modulation. The signed-envelope plot preserves the high and low samples in each time block. The spectrum
shows modulation power against audio frequency. Playback is a separate peak-normalized 16 kHz mono WAV.

## Option

`audio_bw_hz` is the upper audio filter edge. It defaults to 3000 Hz and accepts finite numbers from 1800 to 4500 Hz.
The channel passes frequencies within that distance of the carrier on both sides, with a 300 Hz transition beyond the
edge. The voice filter passes audio from 300 Hz with a 150 Hz transition below that edge.

## Known gaps

- Verification uses synthetic signals. Real AM captures are needed to assess receiver gain, clipping and adjacent signals.
- Carrier offset describes the fitted line over the fragment. Measuring carrier shift under modulation needs separate
  controlled carrier windows.
