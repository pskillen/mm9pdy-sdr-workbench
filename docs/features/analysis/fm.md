# fm: analog FM voice

The built-in `fm` analyser (key-up scope) measures a transmission that looks like **analog FM voice**, the kind an
amateur handheld sends in a 12.5 or 25 kHz channel. It reports the carrier offset, the peak and RMS deviation, the
CTCSS tone or DCS code under the voice, and the audio's bandwidth, hum and signal-to-noise ratio. It runs on every
key-up beside the other analysers and also measures steady tones that pass its gate. The code is
`src/workbench/analysis/builtins/fm.py` and `src/workbench/dsp/fm.py`; the analyser's own page in the Catalog
(`builtins/fm.md`) lists every value.

## The gate

The gate works on the key-up's 48 kHz discriminator signal and costs a few spectra. In order:

| Turned away as | When |
| --- | --- |
| too short | under 0.3 s |
| the carrier comes in bursts | the power envelope's 5th and 95th percentiles are more than 10 dB apart (a DMR direct-mode over) |
| dead carrier | the power from 30 Hz to 3 kHz is under three times what the noise between 4 and 8 kHz predicts for it (discriminator noise rises as the square of the frequency) |
| too noisy to measure | there is more power between 4 and 8 kHz than from 30 Hz to 3 kHz: noise alone, or a signal under the FM threshold |
| confirmed digital frame sync | Detect steps aside when M17, DMR, NXDN, dPMR or P25 confirms its own sync on the key-up |
| a 4800 or 2400 Bd symbol clock | In Detect, a clock line at least 20 times the median is rejected; from 10 times up to 20 times it is rejected when tone share is below 0.10. A steady tone (at least 80 % of power within 30 Hz of one line) bypasses this clock check |

Expect bypasses sync and clock classification, but still requires sufficient length and a measurable signal.
A key-up turned away is listed with its reason under `skipped` in the revision's `fm.json`.

## What is measured

- **Deviation.** `peak_dev_hz` is the 99.5th percentile of the deviation under 4 kHz, the sub-audible tone
  included, and `voice_rms_hz` the RMS of the 300 to 3000 Hz band. `peak_vs_max_pct` compares the peak with the
  channel's nominal maximum (2.5 kHz for `12.5k`, 5 kHz for `25k`) and `over_deviation` checks for excess beyond a 2 % margin after allowing for noise.
- **CTCSS and DCS.** See the analyser's page for the tests. A tone is named by the standard tone within 1 Hz; a DCS
  code is given with the code it would be at the other polarity, because the two are the same signal.
- **Tone share.** `tone_share` is the fraction of power from 30 Hz to 6 kHz within 30 Hz of the strongest line.
  The Decode column shows FM tone at 0.8 or above and FM voice below it; older results without the value show FM voice.
- **Audio.** `audio_bw_hz` (99 % of the power between 300 Hz and 6 kHz lies under it), `audio_above_3k_share`,
  `audio_snr_db` (the loudest tenth of 20 ms blocks over the quietest tenth: speech against the noise in its
  pauses) and `hum_share` (the share of the audio power under 300 Hz, the tone left out).

The flags (`over_deviation`, `tone_missing`, `voice_present` false) are warnings with a note each, never a verdict.
A project grades them with threshold tests: see
[writing a project](../../guide/writing-a-project.md#grading-fm).

## Filtered playback

For each key-up that passes the gate, the worker saves a second 48 kHz mono WAV in `fm/kNN-voice.wav`.
It uses the original clip's 16-bit scale, capture start and sample count, including up to 200 ms of context
at each end and up to 120 s of key-up. The 60 s measurement cap applies only to the measurements.

A forward and reverse elliptic high-pass filter on the centred discriminator suppresses the band through
260 Hz by at least 70 dB and keeps ripple from 300 Hz upwards within 0.1 dB. Filtering every FM result also
suppresses weak signalling that did not pass detection. The filter removes low rumble and leaves the sample
clock unchanged. Neither clip uses de-emphasis. DCS harmonics in the voice band can remain.

## Where it shows

The Decode column and Inspector show the detected CTCSS frequency or DCS code and polarity alias when
available. A non-standard tone is labelled **Tone**. The player defaults to **Filtered** and offers
**Original** when both WAVs exist. The analyser card shows the values, the deviation over the key-up and the audio
spectrum. `results.json` holds the values under `keyups[].values.fm`, and expressions read them as `fm.<value>`.
`keyups.csv` has no fm columns.

## Known gaps

- The voice threshold has only a small real-voice sample; revisit it as more recordings become available.
- A weak digital signal whose clock line is under 10 times the median passes the gate and is measured as voice;
  2-FSK data is not turned away.
- A steady 2400 Hz tone (the M17 preamble alone) is measured as a test tone.
- The standard lists the tone and code are named from (50 CTCSS tones, 104 DCS codes) have not been checked
  against a published source. A tone missing from the list is still measured (`ctcss_measured_hz`) but
  `ctcss_hz` is null, with a note; a DCS code missing from it is not found at all.
- The results list has no FM column and the CSV no FM columns.

The observed peak and percent of the limit include noise. The warning uses `sine_peak_hz` when a single
steady tone fits within the noise. Otherwise it allows 2.5 times the estimated RMS noise below 4 kHz.
The estimate assumes discriminator noise power rises with frequency squared, using 4–8 kHz as the reference.
Other energy there can mask excess deviation. CTCSS amplitude includes compensation for both passes of the low-pass filter.
