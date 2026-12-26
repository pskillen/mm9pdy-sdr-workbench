# Eye card

The Inspector shows a generic **Eye** card for a stored [fsk4](../analysis/fsk4.md) result and dedicated
**DMR** and **M17** cards for [dmr](../analysis/dmr.md) and [m17](../analysis/m17.md). A key-up can have both
a mode card and a generic eye. The mode cards include their own decode details. A historical combined result
keeps the decode in its Eye card.

Each card reads its result from the selected revision's `GET .../keyups/{n}`. The revision displayed in the
Inspector changes when you press **Show** on the "Results updated" notice. The common
[analyser card](../plugins/cards.md) header shows the analyser name, version, status and mode. The shared eye
renderer is in `web/views/eye-panel.js`.

## 4FSK mode

- **Three eyes**: the raw discriminator, **RRC α 0.5** and **RRC α 0.2** (the headline view is marked "(matched)": α 0.5 on M17, α 0.2 on DMR, from `matched_view`; it also gets the accent border, the bold figures column and the phone's first tab), each a density plot (how often a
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
- **2400 Bd (NXDN48 and dPMR).** A generic eye at 2400 symbols/s reads "4FSK 2400 Bd · NXDN48/dPMR" in the card header
  and "2400.0 Bd · carrier …" in the carrier line (a clock line under the gate leaves the rate out). The card has
  **four eyes**, two by two: **Standard (dPMR/NXDN48)** and **Plain RRC α 0.2** side by side, then Raw and RRC α 0.5.
  Neither is called "matched", because which filter matches depends on the radio. The headline, the accent border,
  the bold figures column, the "vs NXDN48/dPMR nominal ±1050 / ±350: …" line, the symbol histogram ("Symbol
  histogram (standard view)") and the phone's first tab are the **standard view**: the dPMR and NXDN48 receive
  filter, where a transmitter that follows the standard reads ±1050 / ±350 Hz. The figures table has the same four
  columns (Standard, Plain RRC, Raw, α 0.5).
  - **Which pulse fits** is a sentence under the headline (`pulse_fit`, see
    [the 2400 Bd standard view](../analysis/fsk4.md#the-2400-bd-standard-view)): "The standard pulse fits better:
    the eye opens 0.44 through the standard filter and 0.16 through plain RRC." When plain RRC gives the more open
    eye the sentence is amber and plain: "Plain RRC fits better: … This transmitter looks off standard, and the
    standard view overstates its deviation. Through plain RRC its levels read ±991 / ±331 Hz.", and an amber **off
    standard** badge goes in the card header and the list's Eye cell. The headline stays the standard view's, so an
    off-standard radio shows off-standard numbers. When the two openings are within 0.03, or the better eye is
    under 6 dB or under 0.2 open, the sentence is "Can't tell which pulse this transmitter uses: …".
  - **Each view is trusted on its own eye.** A view whose eye SNR is under 6 dB has its outer, inner and ratio
    cells struck through and draws no fitted ticks; the others keep theirs. The **Unreliable** line and the struck
    headline follow the standard view (`shaped_decisions_reliable`). H(f) follows the plain view
    (`decisions_reliable`), which it is measured from.
  - The eyes and histogram use a ±1.8 kHz range, and H(f) is drawn only up to 1.4 kHz (no 2.4 kHz or 3 kHz
    figures), against "ideal NXDN48/dPMR RRC". Choosing Analyse as NXDN on a key-up gives it this card next to the
    NXDN card.
  - **A revision analysed before the standard view** (fsk4 2.1.x) stored the standard view's levels, opening and
    SNR but no picture. Its card shows the same four columns and headline, works the verdict out by the same rule,
    and puts "Not drawn: this key-up was analysed before the standard view had a picture. Re-run the analysis to
    draw it." where the eye would be. A 2400 Bd result with no standard figures at all keeps the old three-eye card with the plain
    view as its headline, titled "Plain RRC α 0.2".
- **A closed eye is flagged.** When the analyser says the symbol decisions cannot be trusted (`decisions_reliable`
  false: the matched eye SNR is under 6 dB), an **Unreliable** line under the headline gives its reason in plain words
  ("The eye is too closed to trust the symbol decisions: its SNR is 3.0 dB, under 6 dB … H(f), the fitted outer and
  inner levels and the ratio … are not measurements"). The headline starts "Levels unreliable (closed eye)", the Outer,
  Inner and Ratio rows of the figures table are struck through and grey, the "vs nominal" line and the fitted yellow
  ticks are left out, and H(f) is greyed and hatched, titled "not a measurement", with no figures under it. Eyes, the
  histogram, opening, SNR and the M17 block are still drawn: they do not depend on the decisions.
- **Symbol histogram** (matched view): the distribution of the symbol values in kHz, four clusters, with the nominal levels dashed.
- **H(f)**: the FM path's frequency response against ideal M17 RRC, 10 Hz to 3.6 kHz (1.4 kHz at 2400 Bd) on a log axis (the estimate's last points at the 4 kHz edge are not drawn), −20 to +6 dB, 0 dB
  dashed. Points where the coherence is under 0.5 are drawn faintly. Under it the gain at 1 kHz and the response at
  35 Hz, 300 Hz, 2.4 kHz and 3 kHz, and the caveat from the analyser: H(f) is measured against ideal M17 RRC, so a
  transmitter that shapes its symbols differently shows that shaping as response. A flat line from about 300 Hz to
  2.4 kHz is a clean path; droop at the ends is the path rolling off.
- **M17 block** (when the M17 analyser found sync): "M17 · MM9PDY → @ALL · LSF CRC ok · type 0005", the frame counts
  ("Frames 50 of ~51 (LSF 1, stream 48, EOT)"), the LICH callsigns, and "Pre-FEC BER ≈ 0.00 % (0 of 13,424 bits,
  49 frames, decoder estimate, a lower bound)". The BER is counted from the bits the decoder corrected, so frames it
  could not decode are left out and a poor link reads low: compare the frame count with the expected. A result
  stored before m17 1.2.0 adds a line under the BER: it counted each frame's errors at the timing that decoded best,
  so it reads a little low, and the run should be analysed again. Without sync it says "No M17 sync."
- **DMR block** (when the DMR analyser found SYNCs): in the same styling (`DmrBlock`, from the pure `dmrLines(values)`). Four lines, each left out when it has nothing to say:
  - "DMR · MS sourced · CC 1 · group call 2357910 → TG 9 · LC header ok": the SYNC family, the colour code and the call
    (a private call reads "private call 2351234 → 2357910"). The last part says where the IDs came from: "LC header
    ok" or "LC terminator ok" (a Reed-Solomon pass), "from the embedded LC" (no header; late entry), or "LC check
    failed". With no voice it reads "no voice call: CSBK 2".
  - "Bursts 25 of ~25 in 60 ms frames, 49 % on air (LC header 3, superframes 4: A–F 22, terminator none, CSBK 0)" (a
    continuous key-up says "30 ms frames" and has no on-air share).
  - "Embedded LC: no call ID in any of 3 complete blocks (talker alias and GPS are not read)", or "5 of 6 complete blocks carried a call ID (the rest: talker alias, GPS or a failed checksum)"; the IDs are named only when the over's IDs came from the embedded LC.
  - "FEC BER ≈ 2.11 % (35 of 1,656 bits, 25 bursts: sync, slot type, BPTC, EMB, embedded LC; the voice bits are not
    counted; a lower bound)", with a tooltip that says what is and is not counted.
  - With no DMR voice decoder set: "Voice not decoded: DMR voice is AMBE+2, which the workbench does not decode.
    Set up a decoder: see Voice decoder in the guide." (voice key-ups only). With the owner's decoder set (see [Voice
    decoder](../../guide/voice-decoder.md)) that line gives way to the **Decoded voice** row, as on M17: play, the time,
    the level line starting "AMBE+2" (no Codec 2 readings), warning badges and WAV and MP3 downloads. When the
    decoder fails the row says why in plain words and a note carries the last line it printed.
  - The header's **⋯** menu has one line per voice mode: "DMR voice: <program name>" or "DMR voice: not set", and
    the same for P25 and NXDN.

  Without SYNC (DMR set to Expect on a key-up without DMR sync) it says "No DMR sync." The rest of the card reads DMR
  too: the mode chip says "4FSK 4800 Bd · DMR bursts", a line above the eyes says they are measured over each burst's
  132 symbols with RRC α 0.2 as the headline, the units help gives DMR's ideal ±1944 / ±648 Hz, "vs DMR nominal" is
  the comparison (on a closed eye it says the levels are unreliable and so not compared; M17 reads the same), and the carrier line reads "symbol clock 4799.972 Hz (from the SYNC train) · carrier 42 Hz · 3,300
  symbols over 25 bursts · 1.5 s analysed". A continuous key-up's line does not mention gaps. H(f) is not drawn on a bursty key-up, and a continuous key-up's missing
  frames file is the analyser's own note in the notes list.
- **Notes**: every analyser note not already worded elsewhere on the card (the cap, a gap near the key-up, "BER covers
  N of M frames; the true rate is higher").

## Preamble mode

A key-up that is only the M17 preamble (the D890 "T5" burst) has no eyes and no H(f). The heading says **Preamble**;
three figures read "Raw peak 3.49 kHz", "RMS 2.41 kHz" and "Matched (RRC α 0.5) 2.41 kHz"; then the reading rule, in
the card's own words:

> **Preamble (or a steady 2400 Hz tone).** Read the outer deviation from **RMS** or **Matched**. A correct ±2400 Hz M17
> preamble peaks near ±3.4 kHz raw (√2 × 2400), so a raw peak of about 3.4 kHz is right, not 40 % high.

The symbol histogram has two clusters and depends on the sampling phase. Read the figures above it.
Set `analysers.m17.mode` to `expect` to measure the preamble against M17 nominal. The resulting M17 card can say "No M17 sync".

## Narrow card and phone

Whenever the card is narrower than about 480 px (a phone, or the inspector column on a window under about 1150 px) it is full width and shows **one eye at a time**, chosen with a segmented switch
(`Raw`, `α 0.5`, `α 0.2`, a `radiogroup` with arrow-key movement, α 0.5 first; at 2400 Bd `Standard`, `Plain RRC`, `Raw`, `α 0.5`, Standard first), the eye filling the width. The figures keep three columns (four at 2400 Bd) in
12 px mono; the histogram and H(f) stack. Nothing scrolls sideways.

## A failed analyser

An error or timeout shows the card heading, plain reason, notes and **Re-run**. The button requests
the named analyser for current cards or a full analysis for a historical combined Eye card.

## A key-up with no eye

The key-up response includes relevant skip reasons according to the revision’s frozen visibility policy. The Inspector shows one muted line per returned reason, such as "Eye: none. Too short
(0.12 s)." Unrelated voice and 2-FSK runs usually have no eye result or skip notice.

## Canvases

The NXDN and P25 cards draw their two eyes (raw and the mode's receive filter), figures table and symbol histogram with the same renderer, helpers and closed-eye rules, through one shared **mode card** (`web/views/mode-card.js`, with the drawing in `web/views/eye-draws.js` that this card uses too); see [NXDN](../analysis/nxdn.md) and [P25](../analysis/p25.md).

The fsk2 Decode panel and the text5rm and textk5 cards use the same eye block with two levels: a `raw` and a `decoder` view, a figures table of low tone, high tone, separation, eye SNR and opening, and the histogram, all up front. The levels are labelled in kHz like the four-level eyes, with the fitted tones as ticks and no nominal marks; a closed eye (under 6 dB eye SNR) draws no ticks and strikes the tones and separation through. The pure parts are in `web/two-level-model.js`; see the [fsk2 sidecar](../../../src/workbench/analysis/builtins/fsk2.md) and [TEXT](../analysis/text.md).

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

- **Play** plays the stored 8 kHz WAV (`GET .../revs/{rev}/voice/{n}.wav`). DMR and M17 cards include
  their analyser in the query for playback and downloads. Historical Eye cards use the original URL. It pauses the key-up's clip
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

The selected revision supplies `summary.eye`. Current summaries prefer a sync-confirmed mode (M17, then DMR, then
P25 or NXDN with their own matched-filter figures, which carry `eye_mode`) and fall back to the generic eye. Stored
historical summaries keep their existing shape.

- The list's **Eye** column (desktop) reads "±2402 / ±803 · 0.98" (matched outer, inner, opening; an amber "closed
  eye, unreliable" badge goes on its own line under the figures when the decisions are not trusted, and wraps rather
  than widen the table; at 2400 Bd the figures are the standard view's, with an amber "off standard" badge when
  plain RRC fits better; a 2400 Bd summary stored before fsk4 2.2.0 holds only plain RRC figures, so its cell
  shows them with a "plain RRC: re-analyse" badge whose tooltip says why), "pre 2412" for a
  preamble key-up (its tooltip gives the raw peak, RMS and matched figures) and "—" with no result.
- The **Decode** cell shows "M17 MM9PDY → @ALL · LSF ok" (green when the LSF CRC is ok, "LSF CRC fail" otherwise) when
  the M17 decode found sync and the FSK decoder found none, or "DMR 2357910 → TG 9 · CC 1" (green when a header or
  terminator passed its Reed-Solomon check; `dmrText(eye)`) for a DMR key-up; otherwise the FSK text is unchanged.
  Compare's Decode row reads the same text.
  The phone keeps it.
- [Compare](compare.md) appends Outer (matched), Inner (matched), Ratio, Eye opening, Eye SNR and BER est. rows when
  either side has an eye (Preamble RMS and Preamble matched for preamble key-ups). A side without a value shows "—"
  and no difference. When either side is a generic 2400 Bd eye its figures are shown **per filter**: Outer, Inner,
  Ratio, Eye opening and Eye SNR "(standard)", then the same five "(plain RRC)". A plain RRC figure is never in a
  row called matched and never subtracted from a standard-filter one. An NXDN48 key-up read by the NXDN analyser
  goes in the "(standard)" rows beside it (its own figures are through that filter; `nxdn_rate` 48 in the
  summary). So does a dPMR key-up read by the dPMR analyser (`eye_mode` `dpmr`): all its figures are the standard
  filter's, and its plain RRC comparison is never in these rows. Against another kind of side, an NXDN48 key-up
  stays in the matched rows, already stored ones included: its eye figures were always the standard filter's. An
  NXDN side stored before nxdn 2.0.0 has a BER whose filter its summary never recorded (`nxdn_standard_read`
  absent): the row reads "BER est. (NXDN filter not recorded: re-analyse)", shows the value and gives no
  difference, and neither do its Voice RMS and Under 300 Hz rows. An M17 side stored before m17 1.2.0 (`ber_timing`
  absent) has a BER that reads a little low: beside a side that is not the same, the row reads "BER est. (M17 before
  1.2.0 reads low: re-analyse)" with no difference; two such sides are compared as before. A row's name wraps on a
  narrow screen so the values stay in view. A side with its own matched filter (M17, DMR, P25, NXDN96, generic 4800 Bd) keeps the matched rows,
  with "—" for the 2400 Bd side. A summary stored before fsk4 2.2.0 fills only the "(plain RRC)" rows. A group
  with no values is left out. When either side has a closed eye (`decisions_reliable` false) the Outer, Inner and Ratio labels gain "(unreliable)". A voice pair has the same rows as before. Voice RMS (dBFS), Under 300 Hz (%) and C2 energy rows appear when either side has a decoded voice.

Browser checks: `tests/e2e/test_eye_panel.py`, `tests/e2e/test_dmr_card.py` (the DMR block, the Decode cell and the
phone in light and dark) and `tests/test_web_eye.py`, `tests/test_web_eye_standard.py` (the 2400 Bd standard view) and `tests/test_web_dmr.py` (the pure text); screenshots with
`scripts/demo_shot.py eye-take3`, `eye-preamble`, `eye-real`, `eye-closed` (the closed-eye state), `eye-2400` (a plain RRC pulse at 2400 Bd: four eyes, off standard) and `eye-nxdn48` (a standard pulse) and the `inspector-dmr` and `inspector-m17` scenes from committed captures; the Decoded voice row
has `tests/e2e/test_voice_row.py` and the shots `eye-voice` (a healthy transmitter) and `eye-voice-fault` (the faulty DM-32UV slice, with its warning badges).

## Known gaps

- Compare shows the eye figures, not the eyes side by side, and marks the Outer, Inner and Ratio rows "(unreliable)" when either side has a closed eye, but still shows the numbers.
- No transmit-shaping class name beyond the raw-wider-than-matched note (and, at 2400 Bd, the standard or plain
  RRC verdict), and no occupied bandwidth.
- At 2400 Bd H(f) is still measured against the plain RRC pulse, not the standard one.
- The DMR block does not show a talker alias or GPS from the embedded LC (the analyser does not read them). DMR voice needs a configured decoder.

For an Expect result without frame sync, the mode card shows an amber **no frame sync** warning and any
measurements available. The absence of sync is not a confirmed decode.
