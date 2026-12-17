# fsk2: generic 2-FSK decode and eye

Status: live. `fsk2` decodes a 2-FSK data burst with the project's decode profiles (sync, CRC, fields) and, since 1.1.0, keeps the burst's two-level eye. The Inspector's **Decode** panel shows the decode, then the two eyes (raw, and the decoder's 5-point median view), a figures table (low and high tone, separation, eye SNR, opening) and the symbol histogram, with no disclosure to open. A phone at 390 px fits.

The eye is measured at the bit rate found from the tone crossings, at the sample phase where the symbols split into the two tightest clusters. Eye SNR under 6 dB marks the decisions unreliable (`decisions_reliable` false, with a plain reason): the Decode panel then says the levels are unreliable and strikes the tones through. With no bit clock there is no eye. The 4-level eye's sibling for text messages is in [TEXT](text.md); the shared drawing is described in the [eye panel](../results-review/eye-panel.md).

Values, the eye's method and its bounds are in the [fsk2 sidecar](../../../src/workbench/analysis/builtins/fsk2.md); the decode profiles are in `docs/reference/decode-profile.md`.
