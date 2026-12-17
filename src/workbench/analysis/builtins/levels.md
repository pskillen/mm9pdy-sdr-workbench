# levels 1.3.0

Key-up scope. Measures one key-up found by `detector`. It reports values and flags; it never casts a verdict (a
project's threshold test does that).

- Baseband: as `detector` (channel at DC, 15 kHz lowpass, exactly 48 kHz), for the key-up plus 200 ms either side
  (clipped at the capture or a recorder gap). The FM demodulation is the instantaneous frequency in hertz.
- TDMA key-ups (DMR: 27.5 ms on, 32.5 ms off) are measured over the bursts only. The 0.5 ms power envelope of the
  48 kHz baseband is thresholded halfway in dB between the key-up's 5th and 95th percentiles (floored 60 dB under the
  95th), when they are more than 25 dB apart and the on and off runs look like DMR: bursts near 27.5 ms, gaps near
  32.5 ms, steady to 4 ms. Dropouts, fading and AM on a continuous carrier are not masked. The on-air blocks, eroded by
  1.5 ms each side (the PA
  ramp), gate `offset_demod_hz`, `peak_dev_hz`, `rms_dev_audio_hz` and `level_db`, and a note says so. A continuous key-up
  has no mask and reads as it did before. `offset_hz`, `snr_db` and the series cover the whole key-up.
- `on_air_share`: share of the key-up's envelope blocks above that threshold (before erosion); 1.0 when continuous,
  about 0.48 for DMR (the bursts plus their ramps).
- `length_s`: the key-up's duration from the detector's 10 ms windows.
- `level_db` = 10 log10(mean window power over the key-up / the capture's noise floor); on a TDMA key-up the mean power
  is that of the bursts only.
- `snr_db`: median of the 20 ms SNR trace over the key-up (mean power within +/-6.25 kHz of the channel against the
  15-25 kHz side bins).
- `offset_demod_hz`: median of the demodulated frequency over the key-up (the prototype's `offset`).
- `offset_hz`: power centroid of the key-up's spectrum within +/- half the channel width (default 12.5 kHz, so
  +/-6.25 kHz) around the tuned channel, re-centred on the measured centroid up to four times.
- `peak_dev_hz`: 99th percentile of |demodulated frequency - `offset_demod_hz`| over the key-up. No band-pass, no trim
  (the prototype's definition).
- `rms_dev_audio_hz`: RMS of (demodulated frequency - `offset_demod_hz`) band-passed 300 Hz - 3 kHz (4th-order
  Butterworth, zero phase), over the key-up trimmed 200 ms at each end (PA ramp, mic click). For a short key-up the
  trim is the smaller of 200 ms and 20 % of its length. The band-pass keeps a CTCSS tone below 300 Hz from hiding a
  silent carrier.
- `silent`: `rms_dev_audio_hz` below 10 Hz (default `silent_rms_hz`) or indistinguishable from noise. Not meaningful on a 4FSK key-up (DMR, M17):
  the data itself is the deviation, so it never fires.
- `clip_frac`: share of raw u8 values at 0 or 255 over the key-up. Above 1 % a note says to lower the gain.
- Series: `deviation` (Hz, signed, block-averaged to at most 20 000 points, with a "dead carrier" zone of +/-100 Hz)
  and `snr` (dB, 20 ms).
- A key-up is measured whole, whatever its length: the worker streams it in chunks of at most about 1 M input
  samples in two passes (median offset, spectrum and envelope, then deviation; TDMA adds a pass for the bursts' median), so memory does not
  grow with the key-up.
  The median and the 99th percentile come from 0.1 Hz histograms (accurate to about 0.1 Hz); the band-pass runs
  causally with its state carried across chunks, and the 200 ms of context lets it settle before the key-up.

The raw peak includes discriminator noise and any joined dropouts. Use the filtered FM peak for steady FM.
With at least 10 dB median SNR on continuous signals, the silence check also compares audio RMS with
1.4 times the noise predicted from 4–8 kHz assuming discriminator noise power rises with frequency squared.
A note flags this case. Audio RMS itself stays unchanged. Energy in the guard band can bias this estimate.
