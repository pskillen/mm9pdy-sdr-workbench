# detector 1.4.0

Capture scope. Finds the key-ups (transmissions) in a recording and reports the capture's small series.

- Baseband: the channel is shifted to DC (dongle `offset_hz`), low-passed at 15 kHz and resampled to exactly
  48 kHz.
- Power is the mean of `|baseband|^2` over 10 ms windows (480 audio samples).
- `floor` is the 20th percentile of window power over the whole capture (at least 1e-12), `floor_from: capture`.
- That percentile lands on the transmission when one fills more than about 80 % of the capture, and then nothing is
  hot. So each 10 ms window also takes the nearest point of the `snr` series. Noise alone does not read exactly
  0 dB there (a centred channel or the dongle's filter shape lifts it a few dB), so the capture's own baseline is the
  5th percentile of the SNR, capped at 6 dB, and a window less than 3 dB above it is quiet.
- When fewer than a quarter of the windows are quiet, `floor` is the 20th percentile of the quiet windows' power
  alone (`floor_from: quiet`).
- With fewer than 10 quiet windows (100 ms) there is no noise to measure (`floor_from: snr`). A window is hot when
  its SNR is `threshold_db` above the baseline, and `floor` is an estimate: the median over windows of
  `2.4 P / (snr + 2.4)`, which takes the noise as flat across the 15 kHz baseband (2.4 times the 6.25 kHz SNR
  channel). `levels`' `level_db` is measured against it, so it reads close to what a quiet lead-in would give.
- A window is hot when its power is above `floor` by `threshold_db` (default 10 dB).
- With LoRa or either mesh analyser enabled, each supported search bandwidth adds a check for swept signals.
  In each 10 ms window it compares the upper quartile of bin power outside ±15 kHz within the channel with
  its fifth percentile over time. Five windows above threshold with at most one intervening cold window
  contribute hot windows when the median excess above eight times the adjacent band median is positive. The narrow floor excludes these sweeps when at least ten other windows remain.
  The displayed power and SNR traces still cover the narrow channel.
- Hot runs less than 6 windows (60 ms) apart are joined first; a joined span is a key-up when it holds at least 5 hot
  windows (50 ms of hot time) in total. A train of DMR TDMA bursts (27.5 ms on, 32.5 ms off) is therefore one key-up.
- Project option `hang_s` changes the join gap to 0.06–10 seconds (default 0.06); a gap must be shorter than this value. The five hot-window minimum still applies. `whole_capture: true` instead creates one key-up per gap-free segment, spanning all complete windows, including quiet windows; floor and traces are still computed.
- The recorder's `rec.json` gaps split the capture into gap-free stretches at the cut the recorder reported, and
  key-ups after the first gap carry `after_gap`. The recorder only checks for missing samples once a second, so the
  real discontinuity lies up to a second before the cut and its exact place is not recoverable: a key-up that ends
  within that second before a cut carries `near_gap`.
- Series: `power` (dB, 10 ms), `snr` (dB, 20 ms; mean power within +/-6.25 kHz of the channel against the 15-25 kHz
  side bins), `clip_frac` (share of raw bytes at 0 or 255 per 10 ms), `channel_power` (dB, 20 ms, the in-channel power the SNR is computed from: the prototype's `power_db`). Stretches lost to a gap are null.
- No baseband is kept: memory is bounded by the chunk size, whatever the run length.
