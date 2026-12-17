# Levels: definitions

`levels` (version 1.2.0, key-up scope) measures one key-up. It reports values and flags and never a verdict.

Common to every measurement: the channel is shifted to DC by the dongle `offset_hz`, low-passed at 15 kHz and
resampled to exactly 48 kHz. The key-up span is the detector's 10 ms windows; the context is 200 ms either side,
clipped at the capture start and at a recorder gap.

| Value | Definition |
| --- | --- |
| `length_s` | Key-up duration from the detector's windows |
| `level_db` | 10 log10(mean window power over the key-up / the capture's noise floor); on a TDMA key-up the mean is over the bursts only |
| `on_air_share` | Share of the key-up with the carrier on: 1.0 for a continuous key-up (FM, M17), about 0.48 for DMR bursts (27.5 ms on, 32.5 ms off, plus their ramps) |
| `snr_db` | Median of the 20 ms SNR trace over the key-up: mean power within ±6.25 kHz of the channel against the 15–25 kHz side bins |
| `offset_demod_hz` | Median of the demodulated frequency over the key-up (the bursts only on a TDMA key-up) |
| `offset_hz` | Power centroid of the key-up's averaged spectrum within ± half the channel width (default 12.5 kHz) around the tuned frequency, re-centred on the measured centroid up to four times. TDMA bursts make the median badly wrong (one profiled capture was 31 kHz out); the centroid is not |
| `peak_dev_hz` | 99th percentile of the absolute demodulated frequency minus `offset_demod_hz` over the key-up (the bursts only on a TDMA key-up). No band-pass, no trim |
| `rms_dev_audio_hz` | RMS of the demodulated frequency minus `offset_demod_hz`, band-passed 300 Hz – 3 kHz, over the key-up trimmed 200 ms at each end (the bursts only on a TDMA key-up) |
| `silent` | `rms_dev_audio_hz` below 10 Hz or indistinguishable from noise. Not meaningful on a 4FSK key-up (DMR, M17): the data itself is the deviation, so it never fires |
| `clip_frac` | Share of raw u8 values at 0 or 255 over the key-up; above 1 % a note advises lowering the gain, and the list, the Inspector, Compare and the run verdict card flag the key-up ("clip 5.2 %", "3 key-ups clipped"). Set the gain on the Live clip readout; a project's `gain_db` is only a starting point. The export's `clip_frac` column carries the same figure |

Choices behind the numbers:

- **TDMA key-ups are measured over the bursts.** Between DMR bursts the carrier is off and the discriminator reads
  noise across the whole ±24 kHz band, which used to set a "peak deviation" near 23 kHz. `levels` takes the
  power of each 0.5 ms block of the 48 kHz baseband and thresholds it halfway in dB between the key-up's 5th and 95th
  percentiles (floored 60 dB under the 95th, so noise-free gaps do not drag it down). That counts only when the two are
  more than 25 dB apart (real DMR: about 50 dB) and the on and off runs look like DMR: bursts near 27.5 ms, gaps near
  32.5 ms, each steady to 4 ms. Dropouts, fading, AM and a quiet lead-in or tail on a continuous carrier are never
  mistaken for TDMA, so a carrier that drops out still shows its click noise in `peak_dev_hz`. The on-air blocks, eroded by
  1.5 ms each side (the power-amplifier ramp), gate `offset_demod_hz`, `peak_dev_hz`, `rms_dev_audio_hz` and the
  mean power behind `level_db`; the share of on-air blocks before erosion is `on_air_share`. A note on the key-up
  says so. A continuous key-up has no mask: its values are as before. `offset_hz` (the spectrum centroid), `snr_db`
  and the series still cover the whole key-up.

- The 300 Hz band edge keeps a CTCSS tone (below 300 Hz) from hiding a silent carrier: a 100 Hz tone at 500 Hz
  deviation still reports `silent`, with a large `peak_dev_hz`.
- The 200 ms trim removes the power-amplifier ramp and the microphone click. For a short key-up (a data burst can
  be about 250 ms) the trim is the smaller of 200 ms and 20 % of the key-up's length at each end.
- Running sums and moving averages over many samples accumulate in float64; window means reshape and average per
  chunk.
- A key-up is measured whole, whatever its length: the worker streams it in chunks of at most about 1 M input
  samples in two passes (median offset, spectrum and power envelope, then deviation; a TDMA key-up adds a pass for the bursts'
  median offset), so memory does not grow with the key-up (the envelope is one number per 0.5 ms).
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

The raw peak includes discriminator noise and any joined dropouts. Use the filtered FM peak for steady FM.
With at least 10 dB median SNR on continuous signals, the silence check also compares audio RMS with
1.4 times the noise predicted from 4–8 kHz assuming discriminator noise power rises with frequency squared.
A note flags this case. Audio RMS itself stays unchanged. Energy in the guard band can bias this estimate.
