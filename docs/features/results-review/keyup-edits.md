# Edit key-ups in Results

Open the latest finished revision in the Bench or from **Runs**. Key-up edits stay in a draft until **Re-analyse** queues one job.
The displayed results stay in place until you press **Show** on the “Results updated (rev N):” notice.

## Analyse as

Choose a built-in mode from **Project analysers** or **Other built-ins**, or an available enabled key-up
plug-in. The choice overrides the snapshot's Off setting for that key-up alone. **Automatic** removes the choice.

A **Pending** badge marks each changed key-up in the Inspector and list. The bar counts distinct changed
key-ups across the whole revision, including rows outside the current filter. A correction replaces the
pending choice. Picking the saved value again removes the change. **Discard** restores all saved values
without submitting a job. **Re-analyse** in the bar sends one request for all changes. The results,
audio and applied badges stay on the displayed revision until **Show**. While choices are pending,
the bar replaces the full-run Re-analyse action. **Test again**, **Restore** and
individual analyser re-runs are unavailable. If another device publishes new results first, discard the
old draft before pressing **Show** and make any needed choices on the new revision.

On a phone the bar follows you between the Inspector and list. The browser keeps the draft in session
storage for this tab, run and revision. Reloading and reopening that revision restores it. If storage
is unavailable the bar warns that leaving will lose changes. An unsuccessful submission leaves choices
available for correction or discard. If a job notification is missed, the bar checks the run's analysis
status and the choices in the published revision. An interrupted job leaves the draft available for retry.
A different revision never inherits the draft.

**Show** opens the last marked span after marking, or the selected key-up after changing modes. A manual key-up's choice follows its saved ID
even if its span moves. An automatic key-up's choice follows its capture bounds when they can be matched.
See [analysis of saved edits](../analysis/keyup-edits.md) for the matching rules and API.

## Manual spans

**Mark key-up** shows the capture lanes beside the Results panel on desktop and below the list on a phone.
The overview remains above the Results tabs. The instruction is “Drag or tap twice on a plot, or enter the
start and end in seconds.” Both plots show the draft. **Add key-up**, **Save span** and **Remove key-up** stage changes.
**Review** allows individual undo. A manual mark can be assigned a mode using **Analyse preview as**.

## Detection settings

The aligned tracks compare measured and preview bounds. Dashed preview spans are manual. The server
regroups after 150 ms without a change. **Automatic** uses a minimum gap and a minimum amount of hot
time, each 10–10,000 ms in 10 ms steps. Threshold is 1–40 dB. **Whole capture** takes all complete
windows in each recorder segment. Preview never measures modes or replaces the results on screen.
The [results guide](../../guide/review-results.md#separate-closely-spaced-key-ups) explains the controls.

| Where | Text |
| --- | --- |
| Capture lanes while marking | `Capture lanes. Ctrl+wheel to zoom. Drag or tap twice to mark a span.` |
| Add and edit form names | `Mark key-up span`, `Edit key-up span` |
| Fields | `Start (s)`, `End (s)` |
| Bounds and duration example | `0.600–1.200 s · Length 0.600 s` |
| Replacement preview | `Replaces 1 detected key-up`, `Replaces N detected key-ups` |

The preview counts automatic detections that overlap the draft, including detections already suppressed
in the displayed revision. The server snaps both edges to the segment's 10 ms grid. An overlap within
one window of either edge can change the saved count. The span must contain at least one complete window
in one recorder segment. Manual spans can touch at an edge. Overlap between manual spans is refused.

An automatic detection wholly or partly covered by a manual span is suppressed and its number is left
vacant. Results show “Automatic key-up #N overlaps manual key-up #M. Remove the overlapping manual spans
to restore automatic detection on the next analysis.” The notice lists each overlapping manual key-up
by number. The revision records suppressed bounds in [`summary.json`](../../reference/run-folder.md#revision-summary).

## Feedback

Invalid spans, unknown modes, and stale or busy revisions leave the draft intact. The editor shows
the error beside the preview or pending bar. A failed worker leaves the previous revision current.
If another device publishes first, discard the stale draft and show the new results before editing.

The review panel in `web/views/results.js` owns the marking and the selection after **Show**.
`web/views/analyse-as.js` manages the draft and bar. `web/views/review-preview.js` displays the proposed spans. `web/views/span-editor.js` supplies the shared fields. `web/views/inspector.js` owns the selector and manual
edit controls. See the [results guide](../../guide/review-results.md#mark-a-missed-key-up) for the walkthrough.
