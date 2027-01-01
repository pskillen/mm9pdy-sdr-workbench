# Compare

Two key-ups, from any runs, side by side on the same scales, with a **B - A** column for the numbers. It answers
"is the second key-up the same as the first?" without squinting at two inspectors that scale themselves differently.
The **Compare** tab on the desktop; on a phone A sits over B and the view is reached from the Inspector.

## Choosing the two key-ups

- From the Inspector, **Compare with...** puts the open key-up in **A** and opens Compare. Then pick **B**: a run,
  then one of its key-ups. A run's picker uses its current revision. The run pickers group runs under their project (the selected
  project's group first, then the others by their newest run); an option reads the label, or the start time, and when.
- In Compare itself each side has a run list and a key-up list; changing either rewrites the address.
- **Swap A ↔ B** exchanges them. Only runs that have been analysed are offered.

The address is the state: `#/compare?a=<project>/<id>/<rev>/<n>&b=<project>/<id>/<rev>/<n>`. Opening it shows the
same comparison, and a side that is left out is simply empty. The revision is part of it because results are
immutable per revision; the server keeps the two newest, so an address can outlive its revision, and the pane then
says the results were replaced. A key-up that is not in the revision is reported in words and the other side still
draws.

## What is shared

| Shared | How |
| --- | --- |
| Time | Seconds from each key-up's own start. The longer key-up sets the span; the shorter one's lanes end early. |
| RF and audio dB | Each spectrogram is stored as 8-bit levels between its own floor and peak (`db: [low, high]`). Both are moved onto the lowest floor and highest peak of the pair, so the same power is the same colour. The lane label prints the range. |
| Deviation | The wider of the two symmetric scales, with the dead-carrier zone shaded. |
| SNR | The higher of the two scales, from 0. |

Lanes per side: RF, Audio, Deviation, SNR and a time scale. The clip lane and the player are in the Inspector only.

## Linked zoom

Ctrl+wheel to zoom, drag to pan and double-click to reset, on either side: the other follows, because the two axes are
linked (`linkAxes` in `web/plots/axis.js`). Each axis keeps its own capture times; what is mirrored is the view's
offset from the start of its domain. **Reset zoom** appears in the bar while either is zoomed.

## Numbers

Level, SNR, offset, peak deviation, RMS deviation, length and clipped share, as A, B and **B - A** (signed, with a real
minus sign; a difference that rounds to zero shows no sign). The table sits between the bar and the two panes so every
row is on screen at once. B minus A of Level means little across runs recorded with different gain or sample rate; the
screen does not show either, so check the runs' `run.json` (`dongle`) before reading a level difference. A value either
side lacks gives `—` and no difference. The **Decode** row shows each side's decode summary and **Dead carrier** says
whether the key-up was marked silent. When either side has an eye result (a 4-level FSK key-up, including a synced P25,
NXDN or dPMR one) the table adds Outer (matched), Inner (matched), Ratio, Eye opening, Eye SNR (for a generic 2400 Bd
eye, the same five figures per filter, "(standard)" then "(plain RRC)", as described in
[eye-panel.md](eye-panel.md)) and BER est. rows (Preamble
RMS and Preamble matched for a preamble key-up), then Voice RMS, Under 300 Hz and C2 energy when either side has a
decoded voice; a side without the value shows `—`. See [eye-panel.md](eye-panel.md). The table reads the revision
summaries, not the lanes.

## Copy unique reference

The page heading has **Copy unique reference**: one key-up block for each chosen side and a `page:` line with the
Compare address. A reference with four parts (`project/run/revision/key-up`) is the same text Compare writes in its
address, so a copied one also opens here. See [copy-reference](../copy-reference/README.md).

## Code

`web/views/compare.js`, `web/compare-model.js` (the address, the numbers, the shared scales: pure, tested under
Node), `web/plots/axis.js` (`linkAxes`, `setView`), `web/plots/lanes.js`. Checks: `tests/e2e/test_compare.py`
(the difference equals B minus A for the values the API reports, linked zoom and pan, swap, a missing key-up, the
phone stack) and `tests/test_web_compare.py`. Screenshots: `scripts/demo_shot.py compare`.

## Known gaps

- Two key-ups only; there is no overlay of one on the other, and the eyes themselves are not drawn side by side (only
  their figures are compared).
- No audio player in Compare; open the key-up in the Inspector to listen.
- The phone's bottom bar has no Compare tab; reach it from the Inspector's **Compare**, or by address.
- A is not marked as "the reference" anywhere except by its position, and the table has no tolerance or
  pass and fail.
- The page does not follow a run being replaced by a newer revision; reopen the address or pick again.

Decode uses the same preferred-mode summary and amber no-frame-sync warning as the results list. Older
revisions use their stored fallback fields.
