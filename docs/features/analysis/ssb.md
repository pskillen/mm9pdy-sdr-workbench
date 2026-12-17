# SSB measurements

The built-in `ssb` analyser measures upper and lower single sideband from the shared 48 kHz complex baseband.
Use the suppressed-carrier dial frequency as the marked frequency. USB occupies positive baseband frequencies
and LSB occupies negative frequencies. If playback pitch is off, check the marked frequency for the next capture.

`analysers.ssb.options.sideband` accepts `auto` (the default), `usb` or `lsb`. Automatic detection requires
consistent polarity and at least 8 dB of dominance in two thirds of active windows. A project entry with `mode: expect`
or `--only ssb` requests the mode explicitly. Explicit `auto` uses a 5 dB margin. Both automatic cases need
evidence beyond an isolated spectral line. An explicit fixed sideband can measure a steady test tone or weak
suppression if the requested side has usable energy and the other checks pass. A consistently stronger opposite
sideband gives a mismatch. The gate also checks the wide channel for evidence of AM, FM and FSK.

`analysers.ssb.options.audio_bw_hz` sets the upper audio filter edge. It defaults to 3000 Hz and accepts
finite numbers from 1800 to 4500 Hz. The filter passes 300 Hz through the configured edge, with 150 Hz
transitions outside both edges. It isolates the wanted complex sideband before producing real audio.

Pauses can split one transmission into several detector key-ups, and quiet syllables may fall below the
detection threshold. The analyser measures each fragment independently. It takes up to the first 60 seconds,
trims 20 ms from each end, and requires at least 150 ms after trimming for `auto` or 100 ms for an explicit
fixed sideband. A nearby recorder gap or duration cap adds a note.

For pauses in speech, see the [detector options](../../../src/workbench/analysis/builtins/detector.md) for joining gaps.

## Readings

A successful result stores top-level `auto_mode_match`. It is true when the strict Detect gate
selects the measured sideband. Expect can measure a fixed-sideband tone without that evidence.

| Value | Meaning |
| --- | --- |
| `sideband`, `sideband_source` | `usb` or `lsb`, and `detected` for automatic selection or `project` for an explicit fixed selection. |
| `residual_carrier_dbc` | Power of a persistent line within 150 Hz of the dial, relative to wanted sideband power in dBc. |
| `opposite_sideband_suppression_db` | Wanted-to-mirrored sideband power ratio in dB. Both leakage readings subtract estimated noise power. A component that cannot be resolved leaves an absent reading and an Inspector note. |
| `rf_occupied_bw_hz` | Width in Hz of the central 99% of measured noise-corrected in-channel RF power, including resolved carrier and mirror power. Only spectrum bins clearly above the noise count, so a weak, broad signal near the noise floor reads narrower than it is (this also applies to the audio edges); compare widths on strong captures. |
| `audio_low_hz`, `audio_high_hz` | The 0.5th and 99.5th percentile edges of wanted power in positive audio Hz. If the filter limits a bandwidth measurement, the affected reading is omitted and a note explains why. |
| `mean_power_dbfs`, `peak_envelope_dbfs`, `crest_factor_db` | Mean and 99.9th-percentile wanted complex power in dBFS relative to 127.5² IQ counts, and their difference in dB. Compare power at fixed receiver gain. |
| `analysed_s`, `voice_file`, `voice_seconds`, `voice_t0_s` | Measured duration in seconds, plus the WAV basename, playback duration and capture time of sample zero when a WAV was written. |

The Inspector plots envelope power on the capture axis with a guide at the measured PEP. The audio lane
uses the quantized WAV samples and their exact start time. Older results can have envelope power and a WAV
without a saved playback spectrogram.

The SSB card in the Inspector shows the signed RF spectrum around the dial and a peak envelope-power trace.
**Demodulated audio** plays or downloads the 16-bit, 16 kHz mono WAV. The WAV is peak-normalized after
measurement. The revision holds the result map in `ssb.json`, plots in `ssb/kNN.json` and audio in
`ssb/kNN-voice.wav`. See the [export reference](../../reference/export.md#am-and-ssb) and
[project threshold examples](../../guide/writing-a-project.md#grading-am-and-ssb).

## Real-radio checklist

1. Use fixed receiver gain on the normal bench setup and keep the capture below IQ clipping.
2. Capture USB and LSB separately on the marked dial. Use a known tone and a spoken phrase with pauses for
   each. Use an explicit fixed sideband for the tone and automatic selection for the phrase.
3. Check the reported sideband, recovered tone pitch and where the pauses split the key-ups. Check whether
   the residual carrier and opposite-sideband leakage clear the measurement floor.
4. Record the transmitter settings and retain a short IQ sample for comparison with an independent implementation.

## Known gaps

- Verification uses synthetic IQ. Real captures are still needed to establish how often the detector splits
  speech and how much receiver noise, gain and interference affect leakage readings.
- Dial error is ambiguous with suppressed-carrier speech alone. Identifying transmitter clipping or ALC
  behaviour requires measurements beyond the received envelope.

In Expect with USB or LSB selected, a steady group of test tones can beat at a symbol rate. The clock veto
allows these when the same twelve frequency bins contain over 98% of wanted power in every active window.
The steady-envelope and AM checks still apply.
