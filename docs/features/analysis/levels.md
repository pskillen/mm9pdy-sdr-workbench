# Levels: definitions

`levels` (version 1.1.0, key-up scope) measures one key-up. It reports values and flags and never a verdict.

Common to every measurement: the channel is shifted to DC by the dongle `offset_hz`, low-passed at 15 kHz and
resampled to exactly 48 kHz. The key-up span is the detector's 10 ms windows; the context is 200 ms either side,
clipped at the capture start and at a recorder gap.

| Value | Definition |
| --- | --- |
| `length_s` | Key-up duration from the detector's windows |
| `level_db` | 10 log10(mean window power over the key-up / the capture's noise floor) |
| `snr_db` | Median of the 20 ms SNR trace over the key-up: mean power within ±6.25 kHz of the channel against the 15–25 kHz side bins |
| `offset_demod_hz` | Median of the demodulated frequency over the key-up |
| `offset_hz` | Power centroid of the key-up's averaged spectrum within ± half the channel width (default 12.5 kHz) of its strongest peak. TDMA bursts make the median badly wrong (one profiled capture was 31 kHz out); the centroid is not |
| `peak_dev_hz` | 99th percentile of the absolute demodulated frequency minus `offset_demod_hz` over the key-up. No band-pass, no trim |
| `rms_dev_audio_hz` | RMS of the demodulated frequency minus `offset_demod_hz`, band-passed 300 Hz – 3 kHz, over the key-up trimmed 200 ms at each end |
| `silent` | `rms_dev_audio_hz` below 10 Hz |
| `clip_frac` | Share of raw u8 values at 0 or 255 over the key-up; above 1 % a note advises lowering the gain, and the list, the Inspector, Compare and the run verdict card flag the key-up ("clip 5.2 %", "3 key-ups clipped"). Set the gain on the Live clip readout; a project's `gain_db` is only a starting point. The export's `clip_frac` column carries the same figure |

Choices behind the numbers:

- The 300 Hz band edge keeps a CTCSS tone (below 300 Hz) from hiding a silent carrier: a 100 Hz tone at 500 Hz
  deviation still reports `silent`, with a large `peak_dev_hz`.
- The 200 ms trim removes the power-amplifier ramp and the microphone click. For a short key-up (a data burst can
  be about 250 ms) the trim is the smaller of 200 ms and 20 % of the key-up's length at each end.
- Running sums and moving averages over many samples accumulate in float64; window means reshape and average per
  chunk.
- A key-up is measured whole, whatever its length: the worker streams it in chunks of at most about 1 M input
  samples in two passes (median offset and spectrum, then deviation), so memory does not grow with the key-up.
  The median and the 99th percentile come from 0.1 Hz histograms (accurate to about 0.1 Hz); the band-pass runs
  causally with its state carried across chunks, and the 200 ms of context lets it settle before the key-up.
- Series: `deviation` (signed hertz, block-averaged to at most 20 000 points, with a ±100 Hz "dead carrier" zone) and
  `snr` (dB, 20 ms).

## Fixtures

`tests/fixtures/iq/make_fixtures.py <source-captures-dir>` cuts two real 240 kS/s captures (433.4 MHz, tuned 50 kHz
low, 20 dB gain) into `uv5r-131941.u8` (a UV-5R Mini: quiet voice, then a dead key-up; 1.0–14.9 s of the source) and
`gd77-132456.u8` (a GD77 reference voice with heavy clipping; 1.0–7.6 s). Each has a `.json` with the capture
settings and the bench prototype's key-up values, shifted by the trim. `tests/test_analysis_regression.py` asserts
the prototype's timings, peak deviation and offset within stated tolerances, pins the RMS values (quiet voice about
32 Hz, dead carrier about 2 Hz, GD77 about 70 Hz) and checks the ordering dead < 10 Hz < quiet voice < GD77.
