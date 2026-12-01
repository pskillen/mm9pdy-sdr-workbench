# fm 1.0.0

Key-up scope. Measures a key-up that looks like **analog FM voice**: the carrier offset, the deviation, the CTCSS
tone or DCS code under the voice, and the audio's bandwidth, hum and signal-to-noise ratio. It casts no verdict: the
flags are warnings, and a pass or fail is a project's threshold test.

- **Gate.** A cheap check on the key-up's demodulated frequency. A key-up gets **no fm result at all** (the
  revision's `fm.json` lists it under `skipped`, with the reason) when it is shorter than 0.3 s, when its carrier
  comes in bursts (DMR), when it has no modulation above the noise (a dead carrier), when there is more noise above
  the voice band than modulation in it (noise, or a signal under the FM threshold), or when it has a 4800 or 2400 Bd
  symbol clock (M17, P25, NXDN and other data). A steady test tone is let in even where its line falls on a symbol
  rate (a 1200 Hz tone looks like a 2400 Bd clock).
- **Method.** On the first 60 s, with 50 ms dropped from each end: the carrier offset is the mean of the
  discriminator. The deviation is read under 4 kHz, so discriminator noise does not set the peak. The voice band is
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
for the `12.5k` channel option, 5000 for `25k`), `peak_vs_max_pct`, `over_deviation` (the peak is more than 2 % over the maximum), `voice_present`,
`analysed_s`, `ctcss_found`, `dcs_found`, `audio_bw_hz`, `audio_above_3k_share`, `audio_snr_db`, `hum_share`.

With a tone: `ctcss_hz`, `ctcss_measured_hz`, `ctcss_dev_hz`. With a code: `dcs_code`, `dcs_inverted`, `dcs_alias`,
`dcs_dev_hz`. When the project sets the `ctcss_hz` option: `ctcss_expected_hz` and `tone_missing` (true when no
tone, or another tone, was found).

`audio_snr_db` compares the voice band's loudest tenth of 20 ms blocks with its quietest tenth, so it needs pauses
in the speech: it is null on a steady tone. `hum_share` is the share of the audio power (30 Hz to 3 kHz) under
300 Hz with the CTCSS tone left out; it is null with DCS, which fills that band.

Series: `deviation` (the peak in blocks of at least 20 ms, against capture time) and `audio spectrum` (0 to 8 kHz).

## Options

`channel` (`12.5k` or `25k`, default `12.5k`) and `ctcss_hz` (the tone the transmitter should send), under
`analysers.fm.options` in the project.

## Known gaps

- Checked on synthetic signals only: no real radio capture has been through it yet.
- A weak digital signal whose clock line is under 10 times the median passes the gate and is measured as voice.
  2-FSK data is not turned away either.
- The key-up's audio is the `audio` analyser's clip; fm writes no de-emphasised copy.
