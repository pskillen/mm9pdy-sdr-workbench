# ssb 1.0.1

This key-up analyser measures upper and lower single sideband. It uses the marked frequency as the
suppressed-carrier dial reference. USB occupies positive baseband frequencies and LSB occupies negative
frequencies. Retune the marked frequency if playback pitch is off.

Automatic detection compares the signed voice bands in up to seven 100 ms windows. It looks for at least 8 dB
of dominance in two thirds of the active windows and consistent polarity. An explicit request with
`sideband: "auto"` uses a 5 dB margin. Both automatic cases require evidence beyond one spectral line. With an
explicit fixed sideband, a stable test tone or weakly suppressed opposite sideband can be measured if the
requested side has usable energy and the signal passes the other checks. A consistently stronger opposite
sideband (over 8 dB in two thirds of active windows) gives a mismatch. The analyser checks wideband IQ for
the steady level characteristic of FM and FSK, symbol clocks, and bilateral modulation around a strong AM carrier.

## Measurements

| Value | Meaning |
| --- | --- |
| `sideband`, `sideband_source` | Measured sideband (`usb` or `lsb`) and how it was chosen (`detected` or `project`). |
| `residual_carrier_dbc` | Persistent line within 150 Hz of the dial, measured as power relative to the wanted sideband. |
| `opposite_sideband_suppression_db` | Ratio of wanted power to mirrored-band power. The carrier and mirrored-band readings subtract the estimated noise floor. A component below the measurement floor has an explanatory note and no numeric reading. |
| `rf_occupied_bw_hz` | Width of the central 99% of noise-corrected RF power in the wanted band, any resolved opposite band and any resolved carrier. Bins below the noise threshold are left out, so it reads narrow for a weak, broad signal near the noise floor. |
| `audio_low_hz`, `audio_high_hz` | The 0.5th and 99.5th percentile frequency of wanted-sideband power, expressed as positive audio frequencies. Significant energy at a filter edge makes the affected bandwidth readings unavailable. |
| `mean_power_dbfs`, `peak_envelope_dbfs`, `crest_factor_db` | Mean and 99.9th-percentile wanted complex power relative to 127.5² IQ counts, and their difference in dB. Compare power at fixed receiver gain. |
| `analysed_s` | Duration used for measurement. The first 60 seconds are eligible. The analyser trims 20 ms at each end, leaving at least 150 ms for automatic sideband selection or at least 100 ms for a fixed explicit sideband. |
| `voice_file`, `voice_seconds` | WAV basename and playback duration when the caller supplies an output folder and key-up number. |

The RF spectrum shows signed frequencies around the dial. The envelope-power plot shows the peak wanted power
in each time block. A complex voice filter isolates the wanted sideband before taking the real part for playback.
The 16 kHz mono WAV is peak-normalized after measurement.

## Options

- `sideband` accepts `auto` (the default), `usb` or `lsb`. A fixed sideband requires an explicit request.
- `audio_bw_hz` defaults to 3000 and accepts finite numbers from 1800 to 4500. The voice filter passes from 300 Hz
  through the configured edge, with 150 Hz transitions outside both edges.

## Known gaps

- Long pauses may split a transmission into multiple detector key-ups. Each qualifying fragment is measured
  separately. Controlled USB and LSB bench captures are still needed to check how often real speech splits and
  how much receiver noise and interference limit leakage readings.
- Suppressed-carrier speech alone leaves dial error ambiguous. Crest factor describes received power variation.
  Identifying transmitter clipping or ALC behaviour needs additional measurements.

In Expect with USB or LSB selected, a steady group of test tones can beat at a symbol rate. The clock veto
allows these when the same twelve frequency bins contain over 98% of wanted power in every active window.
The steady-envelope and AM checks still apply.
