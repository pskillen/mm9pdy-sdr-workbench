# Review results

Find and open a finished run, choose how to analyse a key-up, mark a missed transmission or compare two key-ups.

About 5 minutes · desktop or phone · at least one finished run.

**You are here:** **Runs**, which lists the selected project's runs, newest first, with a gauge of the disk used
against the cap.

![The Runs list of Mic gain A/B: two runs, with All projects one click away](img/runs-this-project.png)

## Steps

1. Search by label, notes or frequency. **All projects** lists every project's runs. The **⋯** on a row holds
   **Rename...**, **Notes and files** (downloads), **Copy unique reference** and **Delete...**, which asks first.
2. Click a run's title (or **Open** on a phone). The results take the left column and the Inspector sits on the right.
   The header names the run ("Viewing run ..., not live"). **All runs** goes back.

   ![A run opened from Runs: its header with Re-analyse, the verdict card and one key-up row](img/runs-open-own.png)

   **Run details** shows recording and receiver settings, the latest analysis, sizes and downloads. Change
   **Run name** or **Notes**, then choose **Save details**. This keeps your key-up open and does not run analysis.

   A run from another project opens in an amber frame with **Switch to ...**.

   ![A run of another project: the amber header with Switch to Default project](img/viewer-other.png)

3. Click a key-up row to open it in the Inspector. RF, clipping, mode measurements and the selected audio plot
   share one time axis. Ctrl+wheel to zoom, drag to pan or double-click to reset. **◀ ▶** beside **Mark key-up**, or the
   **Left** and **Right** keys, step through the key-ups on screen; on a phone they move the highlight and keep the
   list in view. **Colour by** colours the strip and the list by table row (the default for a timeline run), step,
   tag, verdict, mode or decoded source ID, so you can match key-ups up at a glance.

   ![Key-up 1 open in the Inspector beside the results list: level, SNR, offset and deviation readouts above RF, FM audio, FM deviation, SNR and clip lanes on one time axis](img/results-inspector.png)

   ![A timeline run coloured by table row: the strip, the By tag rows and the chosen row's tiles share colours](img/results-colour-by.png)
4. **Re-analyse** in the run header repeats the analysis; the list only changes when you press **Show** on the new
   revision. Re-analysis uses the run's saved settings, including any detection changes. Changes to the project settings apply to new runs.
5. To compare, choose **Compare...** in the verdict card or the Inspector: the open key-up becomes **A**; pick a run
   and a key-up for **B**. The Numbers table shows A, B and **B - A** on shared scales.

   ![Compare: the quiet voice against the dead carrier, with the Numbers table](img/compare.png)

   **Swap A <-> B** exchanges the sides. The address can be bookmarked.

## Find a tone or a spur

The RF and audio lanes are drawn coarse (about 156 Hz a column on RF) to fit beside the other lanes. To name a
frequency, press **Expand** (⤢ on a phone) on the **RF** lane, or on the audio lane for the audio it shows: filtered FM, the original FM
discriminator, AM or SSB demodulated audio, or a digital mode's decoded voice. A detailed spectrogram of the key-up
opens, with 11.7 Hz bins (15.6 Hz for AM, SSB and decoded voice; decoded voice stops at 4 kHz), a Hz scale and a dB colour bar. Point at a line, or
touch it on a phone, to read its time, frequency and level under the plot. It takes a moment to compute the first
time: up to a few seconds for a long key-up.

![The RF lane expanded: the carrier at 0 Hz, the voice sidebands, and the readout under the pointer](img/inspector-detail.png)

### Explore the whole capture

**Expand** shows the channel only. To see everything the dongle recorded, press **Waterfall** on the RF lane (or
**Waterfall** in the run header, for the whole run). It opens a full page with the whole width of the capture across,
time up the side with the newest at the top, a spectrum strip under it and a readout for the point you hover or tap:
"+4.21 s from key-up 8 start · +17.42 kHz from carrier (433.417 838 MHz) · −71.5 dBFS · −49.8 dBc".

- Ctrl+wheel zooms time, **Shift** and the wheel zoom frequency, a drag pans, a double click goes back. **[** and **]**
  step between key-ups. On a phone a pinch zooms, a finger pans and a tap reads out.
- The presets **Whole run**, **Key-up + gap**, **±35 kHz** and **Full width** set the window. Every zoom is
  recomputed from the capture, so the detail is real, not stretched.
- **Lock** keeps the colour scale and the FFT size, so two key-ups opened one after the other can be compared by eye.
- The line under the strip says how it was made ("4096-point FFT, 58.6 Hz bins") and when the server sampled
  rather than read everything.

![The waterfall of key-up 1: the carrier at 0 Hz and its sidebands, the key-up's start and end dashed, the DC line, and the readout](img/waterfall.png)

See [Spur hunting](spur-hunting.md) for what to look for.

## Choose an analyser for one key-up

Open the key-up in the Inspector and choose a mode from **Analyse as**. **Other built-ins** includes modes
that were absent or switched off when you recorded the run. For example, picking M17 requests diagnostics
for this transmission even without frame sync. Other key-ups keep their own settings. Choose **Automatic** to clear the
choice and restore the project's mode setting. Pick other key-ups or correct a pick before applying.
The **Pending** badges mark the changes. The bar counts changed key-ups, so picking twice for one
key-up counts once. Returning to the saved setting removes that change.

Press **Re-analyse** in the bar to measure the changed key-ups in one new revision, or **Discard** to
drop all pending choices. On a phone the same bar appears in the Inspector and above the list.
A reload in the same tab keeps the choices for that run and revision. Closing the tab loses them.
When the new results are ready, press **Show** to open them. A saved choice shows
an **analysed as** badge with the analyser name and follows the transmission through later re-analysis
when the workbench can match it.

## Inspect a Yaesu System Fusion call

Select a **YSF** row to see the data type, DG-ID and any checked callsigns. For a short transmission with just a
generic eye, choose **Analyse as → ysf** and apply the change. A **no frame sync** warning means no FICH passed
its checks. Read the matched C4FM eye against the width the radio signalled.

Open the **ysf** disclosure below the histogram, then **YSF frame log**. Expand a frame to see its sync and FICH errors and, when complete,
the received bytes. Times are seconds from the start of the capture. A low error estimate can coexist with missing
frames, so check the frame count too. For **Decoded voice**, use the [DMR decoder](voice-decoder.md) for V/D 1 or V/D 2
and the P25 decoder for Voice FR. Data FR has no speech. The [YSF analyser](../features/analysis/ysf.md) keeps
all the frames even without a decoder.

## Mark a missed key-up

1. Open the latest results for a finished run and choose **Mark key-up** above the capture overview.
2. “Drag or tap twice on a plot, or enter the start and end in seconds.” Use the capture lanes or overview,
   or enter **Start (s)** and **End (s)**. The span must fit inside one recorder segment.
3. Press **Add key-up**. Check the dashed span on the preview strip. Mark as many transmissions as you need.
   Select a preview span and use **Analyse preview as** to assign a mode before measurement.
4. **Adjust span** changes a pending mark. On a saved manual row use **Edit span** and **Save span**, or
   **Remove key-up**. These actions all wait for the same **Re-analyse** button.
5. **Review** lists pending changes with **Undo** beside each one. Choose **Discard** to drop all changes
   or **Re-analyse** to apply them together. Press **Show** to open the results.

A manual span replaces every automatic detection it overlaps, even partly. Results show a notice and leave
the automatic key-up's number vacant. Removing the manual span lets the next analysis restore detections
where no other manual span covers them. Manual spans can touch at an edge. The workbench refuses overlapping
manual spans.

The editor shows “Replaces 1 detected key-up” or “Replaces N detected key-ups” from the draft bounds. The
server snaps the saved edges to the segment's 10 ms grid, so a detection within one window of an edge can
change the count. Saved spans and analyser choices survive **Re-analyse**. See
[key-up editing](../features/results-review/keyup-edits.md).

## Separate closely spaced key-ups

Open **Detection settings** beside **Mark key-up**. Select **Automatic** to find transmissions even if the
project used **Whole capture**. Move **Minimum gap** or enter a value in milliseconds. For example, a
100 ms gap splits at a setting of 100 ms and joins at 110 ms. Compare the aligned **Current** and **Preview**
strips. Select a span to read its bounds. Preview does no decoding.

The slider has 10 ms steps up to 200 ms and larger steps above that. Type either duration for 10 ms
precision across the full range. Below 60 ms, DMR bursts may split and then fall
below the default 50 ms of signal. If this happens, increase the gap or reduce **Minimum signal**.
Changing the threshold or opening an older run can take longer while the workbench reads the recording.

Changes join the pending bar automatically, including **Reset to project settings**, which uses the snapshot
from recording time. **Re-analyse** saves the settings for this run. Other runs and the project stay unchanged.
A manual span still replaces any automatic detection it overlaps. Check the detection notices for mode choices
that no longer match a single transmission.

## Listen to the selected mode

**Analyse as** selects the mode for the Inspector. In automatic mode the Inspector follows the mode saved
in the revision. Use **Play** for FM, AM or SSB audio or for decoded DMR, M17, P25, NXDN, YSF or dPMR voice with capture
timing. On a 2-FSK key-up, **Play** uses the FM-demodulated clip. Click or tap a lane to seek on the same
capture clock. On a phone, tap or drag the strip in the player above the tabs, or focus it and use the arrow keys.

On FM, look for the detected tone or code in **Decode** and beside **Analyse as**. For example, **CTCSS 88.5 Hz**
is a standard tone. **DCS 023N / 047I** means the same signal reads as 023 with normal polarity or 047 with
inverted polarity. **Tone** followed by a frequency means a steady tone fell outside the standard CTCSS matches.

FM playback starts on **Filtered**. Select **Original** to hear the signalling or inspect it with **Expand**.
Switching keeps your place. **WAV** downloads the selected version. Filtering suppresses frequencies below
the 300 Hz voice band, including low rumble. Some higher DCS harmonics can remain. The FM measurements always
use the unfiltered signal. If an older revision has only the original clip, re-analyse to get both versions.

For a digital key-up with a saved transmission list, each row shows the over's start, duration and any reason
voice is missing. Press **▶** beside an over to play just that over. **Real time** plays through gaps as silence.
Choose **Skip gaps** to jump between playable overs and stop after the last one. Missing frames within a
playable over keep their timing. Seeking into a gap in **Skip gaps** moves the cursor to the next playable
over if one remains. The **Voice** strip shows decoded, lost and unavailable coverage. A joined span's **Voice**
tile counts decoded time across all overs. Playback ends at the analysed limit even if the key-up continues.

Below the lanes, **Audio spectrum** shows the estimate at the cursor and the average from the saved audio
spectrogram. For decoded voice, the cursor plot blanks in gaps or unavailable voice and the **Whole-voice
average** remains visible.

When the Inspector cannot play the selected mode, it shows the reason. Use **Play raw FM** when a clip is
available. The audio spectrogram follows the selected WAV. Older FM results can use their saved FM audio
plot. Other older results may have playable audio with no saved plot. Re-analyse to see the matching plot.

FM shows deviation and digital modes show **Symbols** with nominal levels when available. AM shows the signed
envelope with excursions below zero highlighted. SSB shows envelope power with a peak envelope power (PEP)
guide. LoRa, Meshtastic and MeshCore show **Packets** and **Power** in place of playback and SNR. Their older
packet results may show start markers where airtime was unavailable. The **RF** lane in the Inspector displays
roughly −12.5 to +9.9 kHz around the marked frequency. Wide LoRa and mesh channels can extend beyond it.

The AM, SSB and digital voice cards offer their own player and downloads when audio exists. Use the card
player for older digital WAVs that lack capture timing. The two players pause each other and use files from the revision on screen.
AM and SSB WAVs are peak-normalized for listening.

The AM card shows the signed envelope and modulation depth. A clean idle carrier measured on explicit
request has carrier readings and a no-audio note. The SSB card shows which sideband it used and explains
when leakage or bandwidth readings are unavailable. A long pause in SSB speech can split the transmission
into separate key-ups with separate audio. See [AM](../features/analysis/am.md) and [SSB](../features/analysis/ssb.md).

## You should now see

For a run: its key-ups listed and one open in the Inspector. For a compare: two sets of lanes on one time axis and a
**B - A** column.

## On a phone

Runs are cards with **Open**, **Re-analyse**, **Notes and files** and **⋯**. A run's results are on the **Results**
tab; tap a key-up for the Inspector full width and **Back** to return. In Compare, A sits above B.

![Runs on a phone](img/runs-this-project-phone.png)

## If it went wrong

| You see | It means | Do |
| --- | --- | --- |
| The list did not change after **Re-analyse** | It only changes when you ask | Press **Show** |
| "Viewing a run from another project" | That run is not the selected project's | **Switch to ...**, or read it as it is |
| A run will not delete | It is recording or being analysed | Wait |
| The run you made is gone from the Bench | The Bench clears on a switch or **New run** | Open it from **Runs** |
| "No key-ups found in this recording." | No key-up met the detector's criteria | Check the capture lanes. If you see a missed transmission, use **Mark key-up** |

## Next

[Run a guided run](guided-run.md). For the Inspector and key-up flags in full see
[the browser reference](browser.md#inspect-a-key-up); to read results without a browser see
[reading results](agents-reading-results.md). To make an analyser see [writing an analyser](writing-an-analyser.md).

## Mode and sync

The Decode column shows the strongest available mode summary: confirmed digital sync first, then analogue,
then an Expect diagnostic. An amber **no frame sync** badge means the mode was requested for measurement but
its frame sync was not found. Open the Inspector to see the measurements that were possible; this is not a
confirmed decode. Older revisions keep their original summaries.
