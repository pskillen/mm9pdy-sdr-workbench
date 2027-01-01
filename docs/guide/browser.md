# Open the workbench in a browser

> For a walk-through with pictures, start with the [user guide](README.md). This page is the reference.

Start the workbench with `sdr-workbench serve`. Open the pairing link printed in the terminal, or run
`sdr-workbench open` from a second terminal for a server running on loopback. The header shows
**Connected: this browser** when the page is ready. The page follows your system's light or dark appearance.

On desktop, **Bench** shows Run, Live, Results and Inspector together. **Project**, **Runs**, **Compare** and **Catalog**
have their own views. On a phone, use the bottom tabs to move between **Steps**, **Live**, **Results**,
**Project**, **Runs** and **Catalog**. **Catalog** lists everything a project can use (the built-in analysers and
their values, tests, timeline steps, actions, SDK helpers and the results-file format); type in its filter box to
narrow every section. The free-run controls are in **Run** on the desktop and **Steps** on a phone.

The **Project** tab shows what is in the current project (frequencies, tags, analysers, tests, timelines, actions
and files); on a phone it is an accordion with one section open. At the top of the Bench, a pins line says which
workbench the project was made for and which firmware it expects.

The header shows the current project. On desktop, click its name to see the registered projects and pick one; the
list shows each project's folder and why one cannot be opened. On a phone, open **Device options** (⋯) and use
**Switch project**. Every browser follows the choice, and it is kept when the server restarts. You cannot switch
while a run is recording. A project that needs another workbench version is marked **read-only** and cannot start
a run; **changed on disk** means the project's files were edited since it was loaded, and the next run uses the
edit. A project you registered after starting the workbench (`sdr-workbench projects add`) appears after you choose
**Refresh projects** in the same menu (or in the Project tab); you do not need to restart. To write and register a
project, see [writing a project](writing-a-project.md).

On a phone, the header shows **Connected** when the page is ready.

## Record a free run

In a project that has a timeline, press **Free run instead** on the guided run card first.

1. In **Run**, enter the channel frequency. For example, `433.4M` means 433.400 MHz.
2. Choose **Auto** or **Manual** gain. For manual gain, enter a value in dB. A gain of 0 selects Auto.
   Digital AGC is a separate checkbox supported by librtlsdr.
3. Set the PPM correction, sample rate and maximum length in seconds. The estimate below the sample rate shows
   how much time will fit on disk at that rate. Add a label if you want the band to show a name for the run.
4. Choose **Start**. The band shows **LISTENING**, **REC** and the capture clock as samples arrive. The band
   changes to **ON AIR** during a detected transmission. The **Live** panel shows three large readouts while
   recording: **RX level** in dBFS (the channel's level against full scale), **SNR** in dB and **Clip 1 s**, the
   share of I/Q bytes clipped in the last second (red above 1%). RX level and SNR rise at once and fall after a
   short hold, so a bursty signal such as DMR reads as one steady level. Each shows the highest reading of the last
   0.3 s, so it sits slightly above the average: under 1 dB on a signal, about 1 dB on noise alone. Set the gain on the clip readout: a project's
   `gain_db` is a starting point, not a promise. **CLIP**
   appears when more than 1% of I/Q bytes clip in the latest counter window. When the recorder detects gaps,
   the band shows the total missing time, how many gaps it detected and when the latest gap appeared on the capture clock.
5. Choose **Stop** on the recorder strip at the top of the Live column. The strip returns to **IDLE**, and the **Free run** card says **Run stopped**.

If the band turns red and says **NOT RECORDING**, read the Run card for the cause and steps to try.
**Try again** uses the settings already entered. Choose **Edit settings** to change them before retrying.
If the workbench could not save the recording status, check the recording disk. **Try again** saves the previous
run's status before starting a new run.
Use `sdr-workbench serve --demo` to try the controls with synthetic samples.

## Run a timeline

When the current project has timelines, the first things you see on the Bench are the **guided run**: the timeline's
name, its facts and every step listed. With several timelines the title is a select. Press **Start guided run** (or
**Enter**); the frequency comes from the timeline. **Free run instead** is for a plain recording. The card then shows the current step, large,
with its hint, one main button (**Next**, **Start** for a timer, a button per choice, or **Submit** for a form) and
**Skip**, **Redo** and **Abort**. Abort asks why. Every paired browser sees the same step and can press its buttons;
a press that arrives after another browser's is ignored. **Stop** on the recorder strip ends a timeline run as an abort.
A **check** step runs a command by itself and goes on when it passes; when it fails it turns red with what it printed
and offers **Override** (it asks why, and the run record keeps that you let it pass and the reason), **Redo**, **Skip** and
**Abort**.
An **action** step shows the exact command first and, if the project asks for it, waits for **Go**; then its clock counts
up, a tick marks the moment you are asked to act ("press OK · 5 s"), the output follows the newest line, and **Stop
action…** ends it (it asks first). **Skip** and **Redo** wait until it has exited or been stopped. See [actions](../features/actions/README.md)
and [timelines](../features/timelines/README.md).

## Watch and mark a live run

On desktop, **Live** is to the right of **Run**. On a phone, use the **Live** tab for the full waterfall,
FFT, SNR meter and markers. The strip under the phone's small recording banner shows the most recent RF activity
on every tab. New waterfall rows appear at the top and scroll down.

Click or tap a numbered marker to stamp its label on the capture. On the desktop Bench, press **1–9**
when you are outside a text field. To stamp your own label, enter it in **Marker text** and choose
**Add marker**. Check **Key-ups this run** after a transmission ends for its capture time, duration and
the last marker set before it started. The live timing is provisional.

## Read the results of a run

Stopping a run starts an analysis. When it finishes a band at the top of the Bench says "Results updated (rev N)". Choose **Show** (or **Show results** on the run's card) to
list the run's key-ups: time, length, level, SNR, offset, peak and RMS deviation. A **silent** badge marks a
carrier whose audio deviation is under 10 Hz RMS (a transmitter sending no voice), and a **clip 5.2 %** badge
marks a key-up where more than 1% of the samples clipped: lower the gain. The run's verdict card adds "3 key-ups
clipped" when any did. **after gap** and **near gap** mark key-ups next to a stretch of lost samples; a near-gap key-up may have a glitch at its end. **Analyse now** during a recording gives a provisional list from the samples so
far, and **Re-analyse** repeats the analysis of a stopped run. The list only changes when you press **Show** on a
newer revision. The run header above the list names the run and holds **Re-analyse** and **New run**. On the desktop the list takes over the left column; **New run** brings the controls back, and so does switching project. After a reload the Bench is empty and says where the last run is: **Open results** takes you to it. On a
phone the list is on the **Results** tab, which shows fewer columns.

## Inspect a key-up

Click a row in **Results**, or focus the list and press **Up** or **Down**, to open the **Inspector** beside it.
The strip above the list shows the whole capture (SNR in teal, clipping in orange) with each key-up shaded;
click a span to open that key-up. On a phone, tap a row to open the inspector full width and use **Back** to
return to the list.

The inspector shows the key-up's numbers, then lanes that share one time axis: RF spectrogram, audio
spectrogram, deviation, SNR and clipping. Dashed lines mark where the key-up starts and ends. On a **silent**
key-up the deviation trace stays inside the shaded **dead carrier** band (±100 Hz). Use Ctrl+wheel, the zoom buttons or a pinch to zoom,
drag to pan, double-click or **Reset zoom** to go back. **Play** (or **Space**) plays the audio clip from the
start of the key-up and a playhead moves across every lane; click or tap a lane to jump there. The decode
panel under the lanes lists tones, bit rate, CRC, the decoded fields, the payload and the text, or why no
frame was found.

When the revision has AM or SSB audio, the main player uses it. **FM-demodulated clip** opens the generic
clip separately when available.

Click any plot or picture on a card (the Eye card's eyes, histogram and H(f) included) to open it larger in a window
that fills most of the screen: plots are redrawn at the bigger size, pictures keep their own pixels with an **Open
original** link. **Left** and **Right** step through that card's figures, **Esc** (or **Close**) goes back to where
you were. On a phone, pinch to zoom in the window and drag to pan (the page behind does not move); double-tap toggles
between fit and a closer look, and **Reset** returns. A plot is redrawn sharp at the zoomed size. The lanes themselves do not open this way; zoom them instead.

After **Re-analyse**, look for the **Results updated** band on the Bench or **Newer results** in Runs.
The figures on screen still belong to the older analysis. A playing clip keeps playing. **Show** swaps to the new revision and keeps the same transmission open.
See [results review](../features/results-review/README.md) for the details.

**Run details** shows the recording settings and downloads and lets you edit the run name and notes.
**Detection settings** previews the gap, minimum signal duration and threshold for this run.
Manual spans, detector settings and mode choices share one draft until **Re-analyse**.

In a finished run, **Analyse as** in the Inspector queues a choice. **Automatic** queues a return to
the project's settings. Choose **Re-analyse** in the changes bar to apply all choices in one revision
or **Discard** to drop them. **Mark key-up** above the capture overview lets you drag, tap twice or enter capture
times to add a missed key-up. Use **Edit span** or **Remove key-up** on a **manual** row in the Inspector.
Press **Show** when the edited results are ready. See [how to edit key-ups](review-results.md#choose-an-analyser-for-one-key-up).

When the project groups key-ups by tags, **By tag**, **All key-ups** and **Steps** tabs sit above the list. **By tag**
is the bench sheet: one row per combination of tags with what was sent, heard and decoded, the answers you typed and
the worst verdict; click a row to see its key-ups and open one. In **All key-ups** a key-up a Redo set aside is greyed
with **Restore**; press it and **Show** the new results when they are ready. See
[results table](../features/timelines/results-table.md).

The **Decode** column shows a mode summary, such as “FSK 1200 · CRC ok · seq 3” or “FM voice”.
An amber **no frame sync** badge marks a digital diagnostic. The **inferred** badge means the frame format has not been
confirmed against a real capture yet, so treat a decode as a strong hint. The **Export** menu downloads
`results.json`, `keyups.csv`, `power_snr.csv`, `table.csv` or the IQ capture; the same results are written to the run's `export/`
folder for scripts and agents to read (see [reading results without a browser](agents-reading-results.md)).

## Find a past run

**Runs** opens on the project you have selected, newest first, with a gauge of the disk used against the cap;
**All projects** (one click, kept in the address) lists every project's runs. Type in the search box to match a
label, notes, run ID or frequency. Click a run's title (or its row) to open it in Results and the Inspector under a
header that names the run ("Viewing run ..., not live"); **All runs** goes back. The **⋯** on a row holds **Rename…**,
**Notes and files** (the notes and the downloads: `results.json`, `keyups.csv`, `power_snr.csv`, `table.csv`, the IQ
capture and `run.json`), **Copy unique reference** and **Delete…**; **Re-analyse** stays on the row.
A run from another project has an amber header with **Switch to ...**; **Re-analyse this run** acts on that run.
**Re-analyse** repeats the analysis and shows its progress in the row. **Delete** asks first, and **Clear all...**
asks you to type `delete all`. A run that is recording, or being analysed, cannot be deleted.
See [the runs library](../features/results-review/library.md).

## Copy a reference for an AI agent

**Copy unique reference** (**Copy reference** on a phone) sits on the Project view, the Results panel, a run's details
in **Runs**, the Inspector and Compare. It puts a few plain lines on the clipboard that name exactly what you are
looking at, with its folders and API path, and never the token. Paste them into your agent. If the browser will not
let the page copy (plain `http://` on the LAN, or HTTPS before the certificate is trusted), a box opens with the text
selected: press Ctrl+C, or long-press and Copy. See [copy-reference](../features/copy-reference/README.md).

## Compare two key-ups

In the Inspector choose **Compare with...**; the open key-up becomes **A**. In **B** choose a run and a key-up.
Both sides use the same time scale (from each key-up's start), the same dB range and the same deviation range, and
the **Numbers** table shows A, B and **B - A**. Use Ctrl+wheel or drag on one side and the other follows. **Swap A ↔ B**
exchanges the sides, and the address of the page reopens the same comparison. On a phone A sits above B.
See [compare](../features/results-review/compare.md), and the [bench quick start](bench-quick-start.md) for a walk
through from set-up to export.

## Pair a phone

1. Start the workbench with `sdr-workbench serve --lan <address>`, using the computer's private LAN address. The
   pairing link is `https://`: the workbench serves HTTPS on the LAN with its own certificate. The first time, the
   browser warns about it; choose Advanced, then Proceed, and see the [phone camera guide](phone-camera.md) to
   install the certificate once.
2. Open the printed link on the computer and choose **Pair phone**.
3. On the same Wi-Fi, scan the QR code or open the displayed link on the phone. The desktop header shows the
   phone once it connects.
4. To photograph a radio's screen with the phone, open a timeline step that asks for a screen log and tap **Open
   camera**; see [the phone capture sheet](../features/screen-logs/capture.md).

To revoke access, open **Device options** (⋯) and choose **Forget all devices**. Confirm to sign out every
paired browser, including the one you're using. Run `sdr-workbench pair` to get the new link and QR code.

See the [LAN access guide](../features/lan-access/README.md) for bind options and command-line pairing.

## Use it from outside the LAN

If you run an HTTPS reverse proxy with its own sign-in, you can publish the workbench through it: set `public_url`,
and **Pair phone** then shows a link to that address. Pair each device at the public address once (the cookie lasts a
year). Behind Cloudflare Access you can set `auth` to `cloudflare` instead, and the public address needs no pairing
at all. See [public address](../features/public-url/README.md).

On phones, message and packet tables put each field name beside its value. Open the selected
card for the full text, digit measurements or packet bytes. For a 2400 Bd signal the Eye card's
headline is the standard dPMR and NXDN48 view; compare it with the plain RRC view beside it, and read the
line that says which pulse fits. For P25 use C4FM. On NXDN the card
separates signalling differences from blocks that failed CRC. These differences can be
present in the transmitted signal even on a clear recording. See [pulse checks](../features/analysis/pulse-checks.md).

For FM DTMF, choose **Analyse as → dtmf** on a key-up and press **Re-analyse**, or enable `dtmf` in the project. The Inspector lists the digits and their measurements; DTMF has no checksum. See [DTMF analysis](../features/analysis/dtmf.md).

## Projects

The project chip lists the current project and projects used in the last seven days. Select **All projects…** to search every registered project, open one, inspect its details or view its runs. Switching is unavailable while recording.
