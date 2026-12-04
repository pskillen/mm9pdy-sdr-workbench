# AM measurements

The built-in `am` analyser measures full-carrier AM from the shared 48 kHz complex baseband. Automatic
detection looks for a persistent carrier within ±500 Hz of the marked frequency, voice-band power on both
sides, and modulation mostly in phase with the carrier. It checks for evidence of FM, a symbol clock or a
single sideband. A project entry with `mode: expect` or `--only am` can also measure a clean idle carrier. It reports
carrier level, offset and measurement duration, with a no-audio note.

Set `analysers.am.options.audio_bw_hz` to change the upper audio filter edge. It defaults to 3000 Hz and
accepts finite numbers from 1800 to 4500 Hz. The measurement channel extends this far on both sides of the
carrier with a 300 Hz transition. Voice playback uses a 300 Hz low edge with a 150 Hz transition below it.
The analyser takes up to the first 60 seconds of a key-up, trims 20 ms from each end and requires at least
250 ms after trimming. A nearby recorder gap or a duration cap adds a note.

For broadcasts with fades, see the [detector options](../../../src/workbench/analysis/builtins/detector.md) for joining gaps or measuring the whole capture.

## Readings

A successful result stores top-level `auto_mode_match`. It is true when the strict Detect gate passes,
including during an Expect measurement. This evidence can select AM ahead of FM in the summary.

| Value | Meaning |
| --- | --- |
| `carrier_dbfs`, `carrier_offset_hz` | Fitted carrier amplitude in dBFS relative to 127.5 IQ counts, and its frequency offset from the marked frequency in Hz. Compare levels at fixed receiver gain. |
| `positive_depth_pct`, `negative_depth_pct`, `mean_abs_depth_pct` | Positive and negative modulation depths from the 99.5th and 0.5th percentiles, and mean absolute modulation depth. All three are percentages of the fitted carrier amplitude. |
| `over_modulation` | True with at least three distinct excursions below zero beyond the noise margin, each at least two samples long. The signed envelope preserves these phase reversals. |
| `hum_share` | Fraction of modulation power from 30 Hz to the configured upper edge that falls below 300 Hz. |
| `audio_rms_pct`, `audio_bw_hz` | Voice-band RMS as a percentage of carrier amplitude, and the frequency in Hz below which 99% of voice-band power lies. These require usable voice-band modulation. |
| `audio_pause_contrast_db` | Power ratio in dB of the loudest and quietest tenths of 20 ms voice blocks. Available with at least 20 blocks and a spread of at least 6 dB. |
| `analysed_s`, `voice_file`, `voice_seconds`, `voice_t0_s` | Measured duration in seconds, plus the WAV basename, playback duration and capture time of sample zero when a WAV was written. |

The Inspector plots the irregular signed envelope samples on the capture axis, with a zero guide and negative
excursions highlighted. The audio lane uses the peak-normalized WAV's quantized samples and its exact start time.
Older results can have the envelope and WAV without a saved playback spectrogram.

The AM card in the Inspector shows the signed envelope, audio spectrum and any notes. **Demodulated audio**
plays or downloads the peak-normalized 16-bit, 16 kHz mono WAV when available. Playback volume has its own
normalization. Use the stored readings for comparisons. The revision holds the result map in `am.json`,
plots in `am/kNN.json` when present and audio in `am/kNN-voice.wav`. See the
[export reference](../../reference/export.md#am-and-ssb) and
[project threshold examples](../../guide/writing-a-project.md#grading-am-and-ssb).

## Real-radio checklist

1. Use fixed receiver gain on the normal bench setup and keep the capture below IQ clipping.
2. Capture an idle AM carrier followed by a known tone at two modulation depths. Use an explicit AM
   request to measure the idle carrier.
3. Check carrier offset, both depth readings and the signed envelope against the stimulus. Listen to the WAV
   and check the recovered tone.
4. Record the transmitter settings and retain a short IQ sample for comparison with an independent implementation.

## Known gaps

- Verification uses synthetic IQ. The real-radio check is pending.
- The carrier offset describes the fitted line over one fragment. Carrier shift under modulation needs
  separate, comparable carrier windows.
