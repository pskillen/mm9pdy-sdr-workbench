# fm 1.2.0

Key-up scope. Measures a key-up that looks like **analog FM voice**: the carrier offset, the deviation, the CTCSS
tone or DCS code under the voice, and the audio's bandwidth, hum and signal-to-noise ratio. It casts no verdict: the
flags are warnings, and a pass or fail is a project's threshold test.

- **Gate.** Detect skips key-ups that are too short, bursty, unmodulated or too noisy. It also steps aside when
  an enabled digital analyser confirms its frame sync. Otherwise a 4800 or 2400 Bd clock line at least 20 times
  its median is rejected; a line at least 10 times the median is rejected when tone share is under 0.10. A steady
  test tone (tone share at least 0.8) bypasses the clock check. The skip reason identifies the rule. Expect bypasses
  sync and clock classification while retaining the duration, burst, modulation and noise checks.
- **Method.** On the first 60 s, with 50 ms dropped from each end: the carrier offset is the mean of the
  discriminator. The deviation is read under 4 kHz and still includes some discriminator noise. The voice band is
  300 to 3000 Hz; the sub-audible band is under 300 Hz.
- **CTCSS.** The strongest line between 60 and 260 Hz is a tone when it deviates at least 40 Hz, holds at least half
  of the power under 300 Hz and stands 30 times above the band's median. `ctcss_hz` is the standard tone (the 50
  that radios offer) within 1 Hz of it, or null with a note.
- **DCS.** The sub-audible band is sliced at 134.4 bit/s and every 23-bit window is tested as a Golay (23,12) code
  word; a code is found when at least 60 % of the windows are (about 0.4 s is needed). Most codes are also another
  standard code with the bits inverted (023 inverted is 047): `dcs_code` is the reading with a positive frequency
  shift as a 1 bit, `dcs_alias` the other one, and `dcs_inverted` is true only when the inverted reading alone is a
  standard code. A receiver that inverts the spectrum swaps the two.

## Values

Always: `carrier_offset_hz`, `peak_dev_hz` (99.5th percentile, tone included), `voice_rms_hz`, `max_dev_hz` (2500
for the `12.5k` channel option, 5000 for `25k`), `peak_vs_max_pct`, `over_deviation` (a noise-qualified warning above the 2 % margin), `voice_present`,
`analysed_s`, `tone_share` (fraction of 30 Hz to 6 kHz power within 30 Hz of the strongest line), `ctcss_found`, `dcs_found`, `audio_bw_hz`, `audio_above_3k_share`, `audio_snr_db`, `hum_share`.

With a tone: `ctcss_hz`, `ctcss_measured_hz`, `ctcss_dev_hz`. With a code: `dcs_code`, `dcs_inverted`, `dcs_alias`,
`dcs_dev_hz`. When the project sets the `ctcss_hz` option: `ctcss_expected_hz` and `tone_missing` (true when no
tone, or another tone, was found).

`audio_snr_db` compares the voice band's loudest tenth of 20 ms blocks with its quietest tenth, so it needs pauses
in the speech: it is null on a steady tone. `hum_share` is the share of the audio power (30 Hz to 3 kHz) under
300 Hz with the CTCSS tone left out; it is null with DCS, which fills that band.

Series: `deviation` (the peak in blocks of at least 20 ms, against capture time) and `audio spectrum` (0 to 8 kHz).

## Playback

The worker writes a 48 kHz mono WAV with a 300 Hz high-pass filter. The `voice_file` basename is relative
to the revision's `fm/` folder. `voice_t0_s` and `voice_seconds` give its capture start and duration including
context. The `playback audio` spectrogram uses this WAV. Choose **Original** in the Inspector for the
unfiltered clip from `audio`. Filtering affects playback only. DCS harmonics above 300 Hz can remain.

## Options

`channel` (`12.5k` or `25k`, default `12.5k`) and `ctcss_hz` (the tone the transmitter should send), under
`analysers.fm.options` in the project.

## Known gaps

- The voice boundary has been checked on a small number of real voice captures; more recordings are needed.
- Unconfirmed digital signals may pass the clock and tone checks and be measured as voice.
- Neither WAV applies de-emphasis.

The observed peak and percent of the limit include noise. The warning uses `sine_peak_hz` when a single
steady tone fits within the noise. Otherwise it allows 2.5 times the estimated RMS noise below 4 kHz.
The estimate assumes discriminator noise power rises with frequency squared, using 4–8 kHz as the reference.
Other energy there can mask excess deviation. CTCSS amplitude includes compensation for both passes of the low-pass filter.
