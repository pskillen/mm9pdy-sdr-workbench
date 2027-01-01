# Results review

**Status:** In progress

After a run stops, its key-ups are listed in **Results** and one of them is open in the **Inspector** beside the
list. This page describes what each shows, how the lanes share a time axis, and the rules that keep the screen
still while a new analysis revision arrives. The numbers come from the [analysis](../analysis/README.md) worker;
the page reads the displayed revision and submits edits as requests for a new revision.

| Page | Covers |
| --- | --- |
| This page | Results list, overview, Inspector mode selection, source-matched audio and mode lanes, the detailed spectrogram, decode panel, revision behaviour |
| [Inspector Listen](listen.md) | Bounded over playback, gap modes, Voice strip, audio spectrum and phone scrub |
| [Key-up editing](keyup-edits.md) | Analyse as, staged manual spans, run detection preview, suppression and selection after Show |
| [library.md](library.md) | **Runs**: every run in one list, search, labels and notes, open a past run, re-analyse, downloads, delete |
| [Tests and verdicts](../tests-and-verdicts/README.md) | The verdict chip per key-up, the verdict block at the top of the Inspector, the run verdict card and your override |
| [Analyser cards](../plugins/cards.md) | The card every analyser result is shown as, error in place, the stale badge, Re-run, plug-in lanes |
| [eye-panel.md](eye-panel.md) | The **Eye** card for 4-level FSK key-ups: three eyes, levels, histogram, H(f), the M17 decode, the decoded voice player and the preamble reading rule |
| [compare.md](compare.md) | **Compare**: two key-ups from any runs on the same scales, with a B minus A column |
| [waterfall.md](waterfall.md) | **Waterfall**: one run's whole capture, full width, any time window, recomputed per view with a lockable colour scale and dBFS and dBc readouts |

## Layout

- **Review (desktop).** Once the results of the stopped run are shown, the Results panel takes the left column
  (about 60 %), the Inspector the right (about 40 %), and the live columns step aside until **New run** in the run header. The Bench shows only the run it
  recorded, until **New run** or a project switch (see [the browser interface](../web-ui/README.md)).
- **While recording.** Results and Inspector sit below the live columns. Choosing **Analyse now** gives a
  provisional revision, and a click on a row opens the inspector there.
- **Phone.** The **Results** tab shows the overview strip and the list. Tapping a row opens the inspector full
  width with a **Back** button; the browser's Back button does the same and stays on the Results tab. **◀ ▶** beside
  **Mark key-up** move the highlight without opening the inspector, so the strip and the list stay on screen. The player and scrub strip are pinned above the tab bar while the lanes,
  transmission list and spectrum scroll.

## Run verdict card

At the top of the left column, above the list, the **Run verdict** card shows the computed verdict with its source
("fail: voice-has-audio: ... (key-up 2)", the key-up a link), the counts ("1 pass · 0 warn · 1 fail · 0 unrated · 2 analyser
errors"; a clip line, "3 key-ups clipped", appears when any key-up's clipped share is over 1 %), **Override…** (a verdict and a note; it is then shown "set by you" beside the computed one, and **Clear override**
takes it away), **Test again**, **Compare…** and **Export**. A revision made before tests existed shows no card and keeps
the list's own Export menu. The **Inspector** opens with the key-up's verdict block: the worst vote and every vote as
"fail: seq-increments: seq 14, expected 13 (key-up 7)"; a key-up number selects that key-up and "reads levels" scrolls to
that analyser's card.

## Results by tag

A run whose project groups key-ups by tags (a `results_table`, or tags on the key-ups) gets three tabs above the
list: **By tag** (the table, one row per combination of tags, with a totals row), **All key-ups** (the list below)
and **Steps** (the run's step instances and statuses). A run that walked a timeline opens on By tag; a free run opens
on All key-ups. Choosing a row filters the list to its key-ups, shows them as tiles and opens the first. In the list a
key-up a Redo set aside is greyed, says which attempt it was and has **Restore**, which queues a tests-only pass; the
result arrives as a new revision like any other (Show). See [results table](../timelines/results-table.md).

## Results list

One row per key-up: number, capture time, length, a **Verdict** chip (the worst vote of the project's tests; hover for its source and reason), level, SNR, offset, peak and RMS deviation, an **Eye** figure (desktop), the decode
text and flags (`silent`, a `clip 5.2 %` badge for a key-up whose clipped share is over 1 %, `after gap`, `near gap`). A click selects a row; with the list focused, **Up** and
**Down** move the selection. The selected row is highlighted and scrolled into view. Rows are keyed by key-up
number and a row renders again only when its object or its selected state changes.

The **Eye** column reads "±2402 / ±803 · 0.98" for a 4-level FSK key-up, "pre 2412" for a preamble-only one and "—"
otherwise. When the M17 decode found sync and the FSK decoder found none, the Decode cell reads "M17 MM9PDY → @ALL ·
LSF ok" instead of "no sync". A sync-confirmed P25, NXDN or dPMR key-up shows its own matched-filter figures here
(precedence M17, DMR, P25/NXDN/dPMR, generic eye). See [eye-panel.md](eye-panel.md).

Above the Results tabs the **capture overview** draws the whole run: SNR as teal bars, clipped share as orange ticks along
the top, and every key-up's span shaded. Each span is a button (**Key-up 2**) that selects that key-up. The strip
reads the detector's `snr`/`clip_frac` series from `GET .../revs/{rev}/capture` and draws one bar per pixel
(the largest value in it), so a capture of any length draws in the same time. A revision with no key-ups still
shows the strip. **Mark key-up** lets you select a span on the overview or in the capture lanes.

Beside **Mark key-up**, **◀ #7 · 2 of 5 ▶** steps through the key-ups on screen: all of them, or only a chosen table
row's. The selection moves in the strip, the list (or the row's tiles, scrolled into view) and the Inspector beside
them; **Left** and **Right** do the same from anywhere on the page, except while typing in a field or a select, in a
dialog, or with the phone's full-screen Inspector open. The Inspector's own **◀ ▶** walk the same list and are off at its ends.

### Colour by

**Colour by** (beside the stepper) gives key-ups that belong together one colour in the overview strip, the list, the
row's tiles and, for **Table row**, the By tag table, which then reads as the key. The choices are **Off**, **Table
row** (the group-by tag combination; offered when the run has a table), **Step** (the step id, without the attempt),
**Tag: <name>** for each tag the key-ups carry, **Verdict** (the pass, warn and fail colours), **Mode** (the decode
mode) and **Source ID** (the decoded source, such as a DMR or M17 ID). A strip span is filled in its colour with a
solid band along the bottom, over the SNR bars; a list row and a tile get a small swatch whose tooltip names the value.

Colours come from a fixed set of eight per theme, each at least 3:1 on the panel and chosen so every pair stays apart
for red-green colour-blind eyes (simulated protanopia and deuteranopia). They are taken in the order the values first appear (table rows in
the table's order), so a value has the same colour everywhere in a revision. A ninth value on, and a key-up without the
value, are grey. The default is **Table row** for a run that walked a timeline and **Off** for a free run; a change is
remembered in the browser for that project and kind of run. The kind is known once the run's table has loaded, so
**Colour by** and the colours appear then.

## A run with no key-ups

When a revision has no key-ups, the Inspector (on a phone, the Results tab under the list) shows the whole capture
from the detector's own series instead: tiles for the floor, the threshold, the peak SNR and the length, where the
floor came from, and SNR, in-channel power, power and clip lanes on one time axis (Ctrl+wheel to zoom, drag to pan). The
power lanes are scaled to their own range. There is no audio or spectrogram, as those are made per key-up.

## Inspector

Header: key-up number, `silent`, `clip 5.2 %` and `after gap` badges, capture time and length, and previous/next
buttons, and **Copy unique reference** ([copy-reference](../copy-reference/README.md)). Then six measurement
tiles, the audio player, the lanes, the Listen section and the decode panel. Level and clip share stay at the ends of the tile row.
FM shows peak and RMS deviation. AM shows positive and negative modulation depth. SSB shows peak envelope
power and crest factor. Digital voice modes show outer deviation and voice duration. Joined spans sum decoded coverage across all overs.
LoRa and mesh show LoRa channel readings and packet counts. Stored `fsk4`, `dmr` and `m17` results get
their [Eye, DMR and M17 cards](eye-panel.md) under the decode panel. Under those come the [analyser cards](../plugins/cards.md):
the built-ins as one line each, then the project's own analysers alphabetically; a project analyser that names
series in `LANES` adds a lane under the built-in lanes. Analysers of capture scope show on a **Run** card above the
key-up list.

The header also shows the **manual** and **analysed as** badges when applicable. **Analyse as** queues a
change for the open key-up. The [pending bar](keyup-edits.md#analyse-as) applies all changes together or discards them. The applied built-in mode drives the Inspector, with the stored preferred
mode used in automatic mode. Older analogue results with no automatic-match field can still select their
AM or SSB WAV when the summary says FM or lacks a mode. Manual key-ups also offer **Edit span** and
**Remove key-up**.

### Lanes and the shared axis

The lanes and time scale draw against **one** axis object (`web/plots/axis.js`). The axis covers the key-up
plus 200 ms either side; the dashed lines mark the key-up's start and end on every lane.

| Lane | Source | Drawn as |
| --- | --- | --- |
| RF | `spectra` series `rf` | Spectrogram, roughly −12.5 to +9.9 kHz around the marked frequency |
| Audio | `playback audio` from the active WAV's analyser | Spectrogram on the WAV's capture clock. Filtered FM uses `fm`. Original and raw FM use `audio`, with the historical `spectra.af` as a fallback |
| FM deviation | `levels` series `deviation` | Symmetric trace with the ±100 Hz dead-carrier zone |
| Signed envelope | AM series `signed envelope` | Irregular capture-time samples, with zero marked and negative excursions highlighted |
| Envelope power | SSB series `envelope power` | Capture-time peaks and a guide at the measured PEP |
| Symbols | `levels` series `deviation` and nominal levels from the selected digital analyser | Symmetric trace with nominal levels where stored |
| Voice | Selected digital voice map | Decoded, lost and unavailable intervals. The transmission list gives reasons for missing voice. |
| Voice (approx.) | Digital WAV start and duration saved without a voice map | Approximate decoded coverage on the capture axis |
| SNR | `levels` series `snr` | Trace for analogue and digital modes |
| Packets | Selected LoRa or mesh packet table | One span from `t_s` to `t_s + airtime_ms / 1000`, or a start marker when airtime is absent |
| Power | Revision detector series `channel_power` | In-channel power in dB for packet modes |
| Clip | Revision detector series `clip_frac` | Bars for steps over 1 %, full height at 20 % |

Voice from an older revision can play with an empty plot if the revision predates playback series. Plot
availability follows the displayed revision. The Inspector gives a plain reason for missing audio or plots.

The deviation scale fits the 99th percentile of |deviation| (at least 1.5 times the zone), so a one-sample click
at the key-up's edge cannot flatten the trace; it is drawn clipped at the lane edge. A silent key-up's trace
therefore sits inside the shaded zone.

- **Zoom** with the wheel (around the pointer) or by pinching, **pan** by dragging, **double-click** or
  **Reset zoom** to return. Every lane moves together. Lanes redraw on a change of the axis, a resize or a colour
  scheme change, never on playhead movement.
- **Playhead** follows the selected WAV across all lanes. Click or tap a lane to seek. AM and SSB WAVs start
  after a 20 ms trim. WAV sample zero sets the capture origin for the audio lane and cursor. Older AM and SSB
  results use the historical 20 ms offset. Joined DMR, M17, P25, NXDN and dPMR key-ups use the listen WAV, which begins
  at the analysed span edge and runs through silence. Single overs use the primary WAV at its stored `voice_t0_s`.
- **Playback** starts at the key-up edge or at WAV sample zero if voice starts later. FM starts on **Filtered** when available. **Original** switches back to the unfiltered clip at the same position. On a 2-FSK key-up,
  the player uses the FM-demodulated clip. When the selected voice
  is unavailable, **Play raw FM** starts the FM clip on the same axis. Older digital WAVs without capture timing
  play in the analyser card. LoRa, Meshtastic and MeshCore show packet readings without playback controls.
  **Space** plays and pauses when focus is outside buttons and fields. The [Listen section](listen.md) offers
  **Real time**, **Skip gaps**, per-over playback and the audio spectrum.

The spectrogram cells are the packed u8 values from the analysis (`db[0] + v/255 * (db[1] - db[0])` dB) coloured
with the same five colour tokens as the live waterfall.

### Detailed spectrogram (Expand)

The RF and audio lanes are packed to 160 columns to sit with the other lanes: about 156 Hz a column on RF, too
coarse to name a tone or a spur. **Expand** (⤢ on a phone) on the **RF** lane, and on the audio lane whenever it
shows audio, opens a detailed spectrogram of the key-up in the figure modal. The audio view is of the audio the lane
shows:

- **RF**: the 48 kHz channel baseband from −12.5 to +12.5 kHz, in dBFS of the dongle's 8-bit samples.
- **Filtered FM audio** uses the 48 kHz playback WAV from the FM analyser.
- **Original FM audio** (the 2-FSK profile, and **Play raw FM** on any mode): the FM discriminator output from 0 to 8 kHz,
  in dB re 1 Hz deviation (a 1 kHz-deviation tone reads 60 dB).
- **AM and SSB demodulated audio**: the mode's 16 kHz WAV, 0 to 8 kHz.
- **DMR, M17, NXDN, dPMR, P25 and 4-FSK decoded voice**: the 8 kHz WAV the lane plays (the capture-timed listen WAV when the
  span has more than one over), 0 to 4 kHz.

The WAV views are in dBFS of the 16-bit samples and are placed on the capture clock where the player starts that WAV.
RF and FM audio use a 4096-point Hann FFT (11.7 Hz bins) every 10 ms over the Inspector's span (the key-up plus 200 ms
either side); a WAV uses an FFT of about the same length in time (1024 points at 16 kHz and 512 at 8 kHz, both 15.6 Hz bins)
every 10 ms over the WAV. The frequency axis stops at 8 kHz or half the audio's sample rate, whichever is lower. A
key-up whose mode has no audio (no voice decoded, packet modes, nothing selected) has no audio **Expand**. The plot has a frequency axis in Hz on the left, seconds from the key-up's start along the bottom, the
key-up's start and end dashed, and a colour bar from the 5th percentile to the maximum on the right. Moving the
pointer (or a finger) over it reads out the time, frequency and level under it ("+1.573 s · −433.6 Hz · −69.0 dBFS";
"≤" marks a cell at the colour floor). The line under the figure gives the FFT size, bin width and step. The modal's
pinch, ctrl-wheel, pan, double-tap and **Reset** work as for any figure; zoom redraws the same data larger.

The server computes it on request from `iq.u8` (`GET .../revs/{rev}/keyups/{n}/spectrogram?src=rf|af`), or from the
revision's WAV with `src=af&analyser=<mode>` (and `timeline=1` for the listen WAV; see
[analysis](../analysis/README.md#the-server-and-the-page)), and never writes it into the revision, so results stay immutable. Cost is
bounded: a key-up longer than 60 s is cut to its first 60 s and says so, the step widens to keep at most 1000 rows,
one computation runs at a time (shared with the [waterfall](waterfall.md)), and recent key-ups are kept in memory up to 32 MB (both sources from one read of the
IQ; a WAV's body is kept on its own). A key-up already in memory is answered at once even while another is being computed; at most two requests wait
for the running one, for up to 15 s each, and any others get a 503 "Another spectrogram is being computed"
that the modal shows. A revision from before saved geometry reads the capture as it is now, so its result is neither
kept nor marked cacheable. Measured on this machine: about 0.2 s for a 4 s key-up, 0.5 s for 10 s and 2.5 s at the
60 s cap. Reading and resampling the IQ is most of it; the FFTs take under 0.1 s. At the default 4096-point FFT a
1000-row RF body is about 2.8 MB of JSON; a larger `nfft` costs more (about 11 MB at 16384). The page keeps the last
four bodies it fetched.

### Decode panel

The `fsk2` result: profile and **inferred** badge while the profile is unverified, CRC verdict with the CRC
variant, tones, bit rate with its nominal value, bit order, polarity, length, the decoded fields as a table, the
payload in hex (16 bytes a line) and the text. With no sync it says so with the analyser's `reason`.

## Results stay put

The list, the overview and the inspector take an immutable revision object as props and never read a live signal.

- A full-width status band says **Results updated (rev N)** on the Bench or **Newer results (rev N) are ready**
  in Runs. When older figures are on screen the band says so. Pending choices disable **Show** until resolved.
  Dismissing the Bench notice leaves the current figures in place. Until **Show** the list,
  the open key-up, its lanes, the zoom and a **playing clip** stay exactly as they are.
- **Show** swaps the list and the inspector to the new revision. The same transmission stays selected, matched by
  overlap in capture time (key-up numbers can change between revisions); if nothing overlaps, the selection clears.
  After a key-up edit, **Show** follows the edited row's identity or clears the selection after removal.
- Clip URLs include the revision. The server keeps the two newest revisions, so a clip that is playing is safe
  until two newer revisions exist. After that the older revision's files are gone: the inspector then says "These
  results were replaced by a newer analysis" (opening another key-up of it, or playing its clip), and the **Results
  updated** notice stays on screen until you press **Show**.

## Keyboard

| Key | Does |
| --- | --- |
| Up / Down (list focused) | Select the previous / next key-up |
| Left / Right | Step to the previous / next key-up on screen (not in fields, dialogs or the phone's Inspector) |
| Space | Play or pause the clip |
| Browser Back (phone) | Close the inspector and return to the list |
| Ctrl+wheel, pinch, drag, double-click | Zoom, pan, reset on the lanes |
| Expand (RF or audio lane) | Open the detailed spectrogram; Esc closes it |

## Code

The detailed spectrogram is `src/workbench/analysis/detail_spectrogram.py` (server), `web/views/detail-spectrogram.js`
(the Expand spec and fetch), `web/plots/detail-spectrogram.js` (drawing and pointer) and
`web/detail-spectrogram-model.js` (ticks and readout), shown by `openFigureSpec` in `web/views/figure-modal.js`.
`web/views/results.js` (loads revisions, owns the selection and the phone's open/back state),
`results-list.js`, `overview.js`, `web/keyup-colour.js` (Colour by), `inspector.js` (its header links to [Compare](compare.md) and holds the [Copy unique reference](../copy-reference/README.md) button), `decode-panel.js`, `eye-panel.js`, `analyser-card.js`, `run-cards.js`, `web/plots/axis.js`, `web/plots/lanes.js`,
`web/results-cache.js` (fetch-once, frozen). `ReviewPanels` in `results.js` is the Results and Inspector pair, used by
the Bench and by an opened past run alike. Selection lives in `selectedKeyup` in `web/state.js`.
Screenshots of the stepper and Colour by: `scripts/demo_shot.py table-row-open`. Browser checks are in `tests/e2e/test_inspector.py`, `tests/e2e/test_am_ssb_inspector.py`, `tests/e2e/test_figure_modal.py`, `tests/e2e/test_keyup_nav.py`, `tests/e2e/test_keyup_colour.py` and `tests/e2e/test_inspector_listen.py`. Demo scenes include `inspector-voice`, `inspector-dead`,
`inspector-fsk`, `inspector-dmr-transmissions` and `inspector-detail` (the RF lane expanded).

## Decisions

- Detailed spectrograms are computed on demand from `iq.u8`, or from the revision's own WAV for AM, SSB and digital
  voice (the audio the lane shows, not a re-demodulation), and are not stored in the revision. A revision's
  detail is the same on every request, so its address is cached as immutable, like the other revision routes.

## Waterfall explorer

The Inspector's RF lane has a **Waterfall** link, and the run header one too. It opens `#/waterfall`: the run's whole
capture at the width the dongle recorded, time up the side, with a spectrum strip, a readout of time, frequency, dBFS
and dBc, and a colour scale that can be locked. It is the place to look for a spur pair, a fixed line from the
dongle or a key-down comb; see [waterfall.md](waterfall.md) and the guide's
[spur hunting](../../guide/spur-hunting.md). Code: `analysis/waterfall_view.py` and `analysis/derived_gate.py`
(server), `web/views/waterfall-page.js`, `web/plots/waterfall-view.js`, `web/waterfall-model.js` and the two-axis
gestures in `web/plots/axis.js` (page).

## Known gaps

- The waterfall has no spur-pair detector, no view of two key-ups on one scale, no harmonics, long views are sampled
  (the note says how much), and the dongle's band edge is not drawn.
- The detailed spectrogram covers the channel only (±12.5 kHz), not the full capture bandwidth, and has no peak-hold
  or average trace, colour-scale or window controls, FFT size choice in the page (the route takes `nfft`), recompute
  for a zoomed window, or audio above 8 kHz.
- The key-up's marker is not part of the revision summary, so the inspector header does not show it yet.
- The overview does not mark the zoomed window of the inspector.
- Historical results without a voice map have approximate coverage based on the WAV's start and length.
- Playback does not follow the playhead past a zoomed view, and there is no loop or speed control.
- The clip has no deviation or level meter; use the lanes.
- Zoom, pan and seek on the lanes are pointer-only; the player and the list have keyboard controls, the lanes do not.
- After a click on a lane the up and down arrows stop moving the selection until the list is focused again.
- Each overview span is a tab stop, and spans of short key-ups in a very long capture overlap.
- The deviation series is referenced to the median, so a one-sided FSK burst (0 to +4.4 kHz) sits above the lane's
  centre; the analysis may want a different reference for FSK.
- Analyser cards, tags and run verdicts are separate features not built yet. See [library](library.md) and
  [compare](compare.md) for their own gaps.

The Decode column and Compare share the revision's preferred mode: confirmed digital sync first, then an
analogue result, then an Expect diagnostic, with the chosen analyser preferred among digital diagnostics. A digital
diagnostic without frame sync has an amber **no frame sync**
badge; it does not confirm the transmission's mode. Its Inspector card shows available measurements. Older
revisions retain their original summaries and display fallback.
