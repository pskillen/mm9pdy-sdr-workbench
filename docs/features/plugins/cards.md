# Analyser cards

Every analyser result, built-in or the project's own, is shown in the Inspector as one **card shape**, so a custom
measurement reads like a built-in one. A card is made from the stored result alone (`web/views/analyser-card.js`); it
reads no live signal, and a new revision elsewhere never changes it until **Show** is pressed.

## What a card shows

- **Header:** the analyser's name, a badge (**built-in** or **custom**), its version, a status chip and, when the result
  cast one, a verdict chip (`pass`, `warn`, `fail`, `unrated`) with its reason beside it.
- **Values** as a table with their units. Booleans are `yes` / `no` chips; `silent` is styled as the dead-carrier
  badge; a missing value is a dash.
- **Plots:** each series with an `x` list (an x-y series) is a small plot with axis labels and units. A series with
  `t0` and `dt` that the analyser does not name in `LANES` is drawn the same way against seconds. A `density` entry
  is drawn like an eye (the eye palette, row 0 at `y0`), with plain numeric axis labels in your own units.
- **Images** the analyser wrote, inline with their captions. Click one to open it larger (see
  [Opening a figure larger](#opening-a-figure-larger)). Images are only ever an `<img>`, never inlined, so an SVG
  cannot run anything.
- A **table**, its **notes** (the note `inferred` becomes the *inferred* badge) and, if the analyser has lanes, a line
  saying which series are drawn there.

The built-in analysers `levels`, `spectra` and `audio` are a **single line** each (name, badge, version, status): open
one to see its values. Their numbers are already in the tiles and the lanes. `fsk2` is the **Decode** card and `fsk4` the
[Eye card](../results-review/eye-panel.md): the same card, with the decode or the eye content as its body. Below them come
the project's own analysers, alphabetically.

Capture-scope analysers (one result for the whole run) show on a **Run** card above the key-up list.

## Opening a figure larger

Every static figure on a card (each plot, each density, each picture, and the Eye card's three eyes, symbol histogram
and H(f)) opens in a modal that fills most of the window. Click it, or Tab to its enlarge icon (shown on hover and focus,
always on a touch screen) and press Enter. The modal's title is the figure's name; under it are the analyser and the
key-up number.

- A **plot is redrawn** at the modal's size by the same draw function the card used, with a larger label font and
  the device pixel ratio, not a scaled bitmap; it redraws when the window resizes.
- A **picture** is the same `<img>` source at its natural size, scaled down to fit and never up-scaled beyond 2x, with
  an **Open original** link to the same checked address.
- **Left** and **Right** (or the on-screen arrows) step through that card's figures in page order; **Esc**, **Close** or
  a click outside closes the modal and puts focus back on the figure that opened it. On a phone the modal is full
  screen and **Close** sits at the bottom, under the thumb.
- **Zoom inside the modal.** On a phone, pinch zooms about your fingers and one finger drags the figure; the page
  behind never zooms or scrolls. Double-tap goes between fit and 2.5x at the tap, and a small **Reset** appears while
  zoomed. On a desktop, Ctrl or trackpad-pinch wheel zooms (a plain wheel does not), a drag pans, and a double-click
  toggles. Panning stops at the figure's edges, a drag never steps to the next figure (use the arrows), and stepping
  to another figure starts at fit. A plot is redrawn at the zoomed size when the gesture ends (up to 4096 device
  pixels a side), so its lines and labels stay sharp; a picture is scaled by the browser up to twice its own size.
  Held upright on a phone, a plot takes the screen's height rather than a landscape shape.
- The modal keeps what it was opened with. A new analysis arriving, or a card re-drawn from a newer revision, changes
  nothing inside it. While it is open the Bench keys (Enter, S, R), Space for the audio and the list arrows do nothing
  to the page behind.

The Inspector's lanes, the Live FFT and waterfall, the Compare lanes, the overview strip and the pairing QR code
are interactive or live, so they do not open this way.

## Lanes

A project analyser that sets `LANES = ["level"]` and returns a series of that name (`t0`, `dt`, `y`) gets a lane of
its own on the Inspector's shared time axis, under the built-in lanes and labelled with its name. It zooms, pans and
carries the playhead with the others. The names come from the summary row (`summary.json` `plugins.<name>.lanes`).
A series named in `LANES` is not drawn again on the card.

## Statuses

| Status | The card |
| --- | --- |
| `ok` | The values and everything else the analyser returned |
| `error`, `timeout` | The card turns red **in place**: the first line of the reason, the last 40 lines of its log (collapsed on a phone) and **Re-run**. The other cards, the lanes and the decode are untouched |
| `stale` | A **STALE** badge and the reason (for example "file changed but VERSION was not bumped: re-run this analyser", or "VERSION changed from 1.0.0 to 1.1.0", or a reference file that changed), **Re-run**, and the old values are still shown |

A result is stale when the analyser's file, its `VERSION` or a reference file is no longer the one that made it; it is
never given a verdict while stale. See the [analyser contract](../../reference/analyser-contract.md).

## Re-run

**Re-run** asks the server to run this one analyser again over the whole run (`POST /api/runs/{project}/{id}/analyse`
with `{"only": "<name>"}`). That makes a new revision that carries every other result over. The card says it is queued
and nothing else changes: the usual "Results updated" notice appears when the revision is ready, and the card
changes when you press **Show**. A run that is still recording refuses it, in plain words.

## Project view

The Analysers section of the Project view shows each project analyser's last `sdr-workbench selftest`: passed, failed
or timed out, when it ran, and the end of its output when it did not pass; "Self-test not run:
`sdr-workbench selftest <project>`" when it has never run; and **out of date** when the file or `VERSION` changed after
the test ran.

## Where the code is

| Path | What |
| --- | --- |
| `web/views/analyser-card.js` | The card (and `rerunAnalyser`) |
| `web/views/figure-modal.js` | The figure modal: `enlargeable(spec)`, `EnlargeButton`, `FigureModal` (one `<dialog>` in the shell), `ZoomView` (one zoomable figure) and `openFigureImage` (a picture from any address, no card) |
| `web/views/run-cards.js` | The Run card for capture-scope analysers |
| `web/views/inspector.js` | The cards under the lanes, the plug-in lanes |
| `web/plots/xy.js`, `web/plots/density.js` | The plots the card reuses |
| `src/workbench/server/routes_results.py` | `analyse` with `only`; the image route (PNG or SVG, path-checked, its own `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`) |

## Known gaps

- A card plots each x-y series on its own; there is no overlay of two series on one plot.
- A series with `kind: "spectrogram"` has no card plot (a lane could draw it; none does for plug-ins yet).
- Tests, the verdict roll-up and "decided by" are not here yet; a verdict chip is the analyser's own.
