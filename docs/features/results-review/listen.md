# Inspector Listen

The Inspector reads the displayed revision's selected analyser result. The main player, the Voice strip, the
transmission list and the phone scrubber use capture seconds. The list and player read the selected DMR, M17, P25
or NXDN analyser's saved [voice map](../../reference/analyser-result.md#digital-voice-timing). The selected audio's
[playback spectrogram](README.md#lanes-and-the-shared-axis) supplies the spectrum plots.

## Playback

| Control | Behaviour |
| --- | --- |
| **Play** in **Real time** | Plays the key-up with silence through gaps and missing digital voice. For a joined span, the listen WAV covers the analysed prefix. For a single over, the primary WAV starts at its stored `voice_t0_s`. |
| **Play** in **Skip gaps** | Seeks between playable overs and stops at the last one's end. Silence inside a playable over keeps its original timing. |
| **▶** beside an over | Starts at the over's first time in the WAV and stops at its last time in the WAV. An unavailable over displays its saved reason. |
| Lane click or phone scrub | Seeks on the capture clock, including while paused. In **Skip gaps**, a gap seek goes to the next playable over or the last playable end. |
| **Filtered** / **Original** | FM starts on the filtered WAV when available. Switch without losing the current playback position or pause state. **WAV** saves the selected version. |
| **Play raw FM** | When the selected audio is unavailable, plays the saved FM clip using its capture start. |

Over starts are relative to the key-up start. Each row shows its RF duration and uses the stable ID from the saved map.
The Voice strip marks decoded, lost and unavailable coverage at full resolution as you zoom. Unmarked time is
signalling or time between overs. The pinned phone strip shows the whole key-up even when the lanes are zoomed or
scrolled away. Tap or drag to seek. With the strip focused, the arrow keys move by 1% of the span, Page Up and Page
Down move by 10%, and Home and End seek to the edges. Moving backward with the keyboard in Skip gaps crosses to
the previous playable over.

The **Voice** tile sums decoded coverage across a joined span. Single-over and historical results use the saved
voice duration. Analyser card players and downloads use their primary audio files.

## Spectrum

**At cursor** uses the nearest saved spectrogram row when both the cursor and the row's centre are in decoded
coverage. **Whole-voice average** uses all row centres in decoded coverage. It converts packed dB values back to
linear power per bin, averages in power, then displays the result in dB. The average stays visible as the cursor
crosses silence or unavailable voice. For FM, raw FM and analogue audio, the same plots use the selected audio's time
range and show an **Average audio spectrum**. The plots estimate FFT bin power from quantized spectrogram rows.

## Implementation

- `web/inspector-audio.js` chooses the WAV, the selected voice map and the matching series from the displayed revision.
- `web/views/listen.js` renders the main player, phone scrub strip, list and spectrum. `web/listen-model.js` calculates
  the playable intervals, seek positions and spectrum values.
- `web/plots/lanes.js` positions the Voice intervals on the zoomed axis. The spectrum listens for playhead changes and
  redraws when the cursor reaches a different spectrogram row.
- Gap mode and bounded playback are view state. A new revision updates the open key-up and its audio when you press **Show**.

## Known gaps

- Older revisions use the timing and plots present in their saved results. Re-analyse to obtain per-over controls and
  source-matched plots where the current analyser supports them. A historical digital file without capture timing
  can still play from its analyser card.
- The spectrum has the time spacing, frequency binning and clipped dB range of the saved spectrogram. A very short
  decoded interval can fall between its row centres.
