# Review results

Read runs you have already made: find one, open it, analyse it again and compare two key-ups.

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

   A run from another project opens in an amber frame with **Switch to ...**.

   ![A run of another project: the amber header with Switch to Default project](img/viewer-other.png)

3. Click a key-up row to open it in the Inspector: its numbers, the RF and audio spectrograms, deviation, SNR and
   clipping on one time axis, and **Play**. Scroll to zoom, drag to pan, double-click to reset.
4. **Re-analyse** in the run header repeats the analysis; the list only changes when you press **Show** on the new
   revision.
5. To compare, choose **Compare...** in the verdict card or the Inspector: the open key-up becomes **A**; pick a run
   and a key-up for **B**. The Numbers table shows A, B and **B - A** on shared scales.

   ![Compare: the quiet voice against the dead carrier, with the Numbers table](img/compare.png)

   **Swap A <-> B** exchanges the sides. The address can be bookmarked.

## Listen to AM and SSB

When a key-up has an AM or SSB measurement, open its mode card in the Inspector. Use **Play** or **WAV**
in the **Demodulated audio** row. Starting this player pauses the key-up clip. The WAV belongs to the
revision on screen, and its volume is peak-normalized for listening.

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
| "No key-ups found in this recording." | Nothing stood above the noise floor | Read the SNR and power lanes the Inspector shows instead. A flat SNR means nothing was heard: check the frequency and the radio |

## Next

[Run a guided run](guided-run.md). For the Inspector and key-up flags in full see
[the browser reference](browser.md#inspect-a-key-up); to read results without a browser see
[reading results](agents-reading-results.md). To make an analyser see [writing an analyser](writing-an-analyser.md).

## Mode and sync

The Decode column shows the strongest available mode summary: confirmed digital sync first, then analogue,
then an Expect diagnostic. An amber **no frame sync** badge means the mode was requested for measurement but
its frame sync was not found. Open the Inspector to see the measurements that were possible; this is not a
confirmed decode. Older revisions keep their original summaries.
