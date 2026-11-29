# Eye card

Open a key-up that the built-in [fsk4 analyser](../analysis/fsk4.md) measured (4-level FSK at 4800 symbols/s: M17,
DMR, NXDN96) and the Inspector shows an **Eye** card under the decode panel. A voice or 2-FSK key-up has no `fsk4`
result and no card; nothing else about the Inspector changes. The card draws what `GET .../keyups/{n}` returns under
`results.fsk4`; it takes that result as a prop and reads no live signal, so like every result component it changes
only when you press **Show** on a "Results updated" notice.

It is an [analyser card](../plugins/cards.md): the common header (`fsk4`, a **BUILT-IN** badge, its version and status) with the mode and the protocol ("4FSK 4800 Bd · M17") beside it, and the eye content as the card's body. A failed `fsk4` shows the card's error, in place, with **Re-run**. Code: `web/views/eye-panel.js`,
`web/eye-model.js` (the pure text and figures, tested under Node), `web/plots/density.js`, `web/plots/xy.js` and
`web/plots/canvas.js`.

## 4FSK mode

- **Three eyes**: the raw discriminator, **RRC α 0.5 (matched)** and **RRC α 0.2**, each a density plot (how often a
  trace of two symbols passed through each cell, on a log scale in the same deep-navy palette as the spectrogram
  lanes, so it reads the same in light and dark). The y axis is in kHz, the x axis from one symbol before the symbol
  instant to one after, the instant itself a faint line at 0. Dashed lines mark the **nominal** levels
  (±2400 and ±800 Hz for M17) when the protocol is known; short solid yellow ticks at the right edge mark the view's
  own **fitted** four levels. A caption under each eye gives its opening and eye SNR. The matched eye has an accent
  border.
- **Figures table**: outer, inner, ratio, eye SNR and opening for the three views, the matched column emphasised.
  Under it "vs M17 nominal ±2400 / ±800: +0.1 % / +0.3 %" when a protocol is known, otherwise a line saying there is
  no protocol to compare with.
- **Why the matched view is the headline.** Outer and inner are read through the M17 receive filter (RRC α 0.5),
  scaled so an ideal M17 signal reads ±2400 / ±800 Hz. The raw view reads higher (about ±2576 on an ideal signal)
  because the RRC pulse overshoots between symbols. The card says so. When the raw eye opens wider than the matched
  one it adds that the transmitter may shape its symbols for a plain discriminator rather than M17's RRC; that is an
  observation, not a class.
- **Symbol rate and carrier**: "4800.0 Bd · carrier −114 Hz · 9735 symbols · 2.0 s analysed". A note appears when the
  rate reads more than 0.1 Hz off 4800 (the clock is tracked through the key-up).
- **A closed eye is flagged.** When the analyser says the symbol decisions cannot be trusted (`decisions_reliable`
  false: the matched eye SNR is under 6 dB), an **Unreliable** line under the headline gives its reason in plain words
  ("The eye is too closed to trust the symbol decisions: its SNR is 3.0 dB, under 6 dB … H(f), the fitted outer and
  inner levels and the ratio … are not measurements"). The headline starts "Levels unreliable (closed eye)", the Outer,
  Inner and Ratio rows of the figures table are struck through and grey, the "vs nominal" line and the fitted yellow
  ticks are left out, and H(f) is greyed and hatched, titled "not a measurement", with no figures under it. Eyes, the
  histogram, opening, SNR and the M17 block are still drawn: they do not depend on the decisions.
- **Symbol histogram** (matched view): the distribution of the symbol values in kHz, four clusters, with the nominal levels dashed.
- **H(f)**: the FM path's frequency response against ideal M17 RRC, 10 Hz to 3.6 kHz on a log axis (the estimate's last points at the 4 kHz edge are not drawn), −20 to +6 dB, 0 dB
  dashed. Points where the coherence is under 0.5 are drawn faintly. Under it the gain at 1 kHz and the response at
  35 Hz, 300 Hz, 2.4 kHz and 3 kHz, and the caveat from the analyser: H(f) is measured against ideal M17 RRC, so a
  transmitter that shapes its symbols differently shows that shaping as response. A flat line from about 300 Hz to
  2.4 kHz is a clean path; droop at the ends is the path rolling off.
- **M17 block** (when the decoder found sync): "M17 · MM9PDY → @ALL · LSF CRC ok · type 0005", the frame counts
  ("Frames 50 of ~51 (LSF 1, stream 48, EOT)"), the LICH callsigns, and "Pre-FEC BER ≈ 0.00 % (0 of 13,424 bits,
  49 frames, decoder estimate, a lower bound)". The BER is counted from the bits the decoder corrected, so frames it
  could not decode are left out and a poor link reads low: compare the frame count with the expected. Without sync it
  says "No M17 sync."
- **Notes**: every analyser note not already worded elsewhere on the card (the cap, a gap near the key-up, "BER covers
  N of M frames; the true rate is higher", "No protocol: set `analysers.fsk4.options.protocol` …").

## Preamble mode

A key-up that is only the M17 preamble (the D890 "T5" burst) has no eyes and no H(f). The heading says **Preamble**;
three figures read "Raw peak 3.49 kHz", "RMS 2.41 kHz" and "Matched (RRC α 0.5) 2.41 kHz"; then the reading rule, in
the card's own words:

> **Preamble (or a steady 2400 Hz tone).** Read the outer deviation from **RMS** or **Matched**. A correct ±2400 Hz M17
> preamble peaks near ±3.4 kHz raw (√2 × 2400), so a raw peak of about 3.4 kHz is right, not 40 % high.

The symbol histogram (two clusters; its bars depend on the sampling phase, so read the figures above) and the M17 block follow ("No M17 sync" is normal here). Under `protocol: auto` a
preamble has no protocol, so the "No protocol" note tells you to set `protocol` in the project to get a nominal
comparison.

## Narrow card and phone

Whenever the card is narrower than about 480 px (a phone, or the inspector column on a window under about 1150 px) it is full width and shows **one eye at a time**, chosen with a segmented switch
(`Raw`, `α 0.5`, `α 0.2`, a `radiogroup` with arrow-key movement, α 0.5 first), the eye filling the width. The figures keep three columns in
12 px mono; the histogram and H(f) stack. Nothing scrolls sideways.

## A failed analyser

If the `fsk4` result is an error or a timeout the card shows only its heading, a plain-words line and the notes.

## A key-up with no eye

A key-up the analyser turned away (too short, no 4800 Bd clock, a weak clock line, or a two-level signal) has no
`fsk4` result. Where 4FSK is in play (the project sets up `analysers.fsk4`, or another key-up of the revision got an
eye) `GET .../keyups/{n}` adds `"skipped": {"fsk4": "<reason>"}` from the revision's `fsk4.json`, and the inspector shows
one muted line in place of the card: "Eye: none. Too short (0.12 s)." or "Eye: none. No 4800 Bd symbol clock (strongest line 1200 Hz)." (the reason, capitalised)
Otherwise (a voice or 2-FSK project) there is no `skipped` field and nothing is shown. A key-up with a result has no
`skipped` field.

## Canvases

Each canvas is sized in device pixels, redrawn when it is resized or the colour scheme flips, and has an `aria-label`
that states its content ("Matched eye, RRC alpha 0.5: open 0.98, levels ±2402 and ±803 Hz").

Click an eye, the symbol histogram or H(f) (or its enlarge icon) to open it in the figure modal: the same draw function
runs again on a canvas that fills the window, with a larger label font, and **Left** and **Right** step through the
card's five figures. The modal is bound to the revision the card showed. See
[opening a figure larger](../plugins/cards.md#opening-a-figure-larger).

## Decoded voice

Under the M17 lines, a key-up whose M17 voice the analysis decoded gets a **Decoded voice** row (nothing for an older
analysis, a DMR or NXDN key-up or one with no M17 sync):

```
Decoded voice  [▶ Play]  0.00 / 3.12 s   Codec 2 3200 · −19.2 dBFS · 14 % under 300 Hz · energy 23     [WAV] [MP3]
               4 of 78 frames missing: silent in the audio.
```

- **Play** plays the 8 kHz WAV the analysis wrote (`GET .../revs/{rev}/voice/{n}.wav`). It pauses the key-up's clip
  player when it starts, and the clip player pauses it. The key-up's own lanes and playhead are not tied to it.
- The **level line** is the codec rate, the RMS over the speech (the blocks above −55 dBFS), the share of energy under
  300 Hz and, at 3200 only, the Codec 2 energy index. A voice with nothing above −55 dBFS reads "no speech above −55 dBFS".
- **WAV** and **MP3** download as `<run id>-k03-voice.wav` and `.mp3`. When the LAME library is not installed on the
  workbench computer the MP3 button is disabled, its tooltip and a line under the row say why, and the WAV still works.
  A revision analysed before MP3 downloads existed shows no MP3 button.
- **Warning badges** **silent voice**, **quiet voice** (under −36 dBFS) and **bass-heavy voice** (over 70 % of the energy
  under 300 Hz) sit in the card's header and in the row, in the Inspector header and in the results list's flags column.
  They are amber, never red: they are warnings with no verdict, and nothing in the workbench fails a key-up on
  quiet or bassy speech. Under the level line one sentence says what the reading usually points at (a DC offset on the
  microphone signal, low microphone gain), taken from the analyser's own note.
- When the voice was not decoded the row says why in one line and has no buttons: "Encrypted (AES 128): the voice cannot be
  decoded without the key.", "Packet mode: no voice in this transmission.", "Data-only stream: no voice.", "No link setup
  frame was recovered, so the codec is unknown and the voice was not decoded.", "No voice frames were decoded.", or "Codec 2 is not
  installed on the workbench computer (libcodec2), so the voice was not decoded."
- If the revision on screen has been replaced and its files are gone, Play says "These results were replaced by a newer
  analysis" and is disabled.

## In the results list and Compare

- The list's **Eye** column (desktop) reads "±2402 / ±803 · 0.98" (matched outer, inner, opening; "· closed eye,
  unreliable" is added when the decisions are not trusted), "pre 2412" for a
  preamble key-up (its tooltip gives the raw peak, RMS and matched figures) and "—" with no result.
- The **Decode** cell shows "M17 MM9PDY → @ALL · LSF ok" (green when the LSF CRC is ok, "LSF CRC fail" otherwise) when
  the M17 decode found sync and the FSK decoder found none; otherwise the FSK text is unchanged. The phone keeps it.
- [Compare](compare.md) appends Outer (matched), Inner (matched), Ratio, Eye opening, Eye SNR and BER est. rows when
  either side has an eye (Preamble RMS and Preamble matched for preamble key-ups). A side without a value shows "—"
  and no difference. When either side has a closed eye (`decisions_reliable` false) the Outer, Inner and Ratio labels gain "(unreliable)". A voice pair has the same rows as before. Voice RMS (dBFS), Under 300 Hz (%) and C2 energy rows appear when either side has a decoded voice.

Browser checks: `tests/e2e/test_eye_panel.py` and `tests/test_web_eye.py`; screenshots with
`scripts/demo_shot.py eye-take3`, `eye-preamble`, `eye-real` and `eye-closed` (the closed-eye state); the Decoded voice row
has `tests/e2e/test_voice_row.py` and the shots `eye-voice` (a healthy transmitter) and `eye-voice-fault` (the faulty DM-32UV slice, with its warning badges).

## Known gaps

- Compare shows the eye figures, not the eyes side by side, and marks the Outer, Inner and Ratio rows "(unreliable)" when either side has a closed eye, but still shows the numbers.
- No transmit-shaping class name beyond the raw-wider-than-matched note, and no occupied bandwidth.
- A DMR TDMA burst has gaps and smears the eye.
