# Edit key-ups in Results

Open the latest finished revision in the Bench or from **Runs**. Key-up edits queue an analysis job.
The displayed results stay in place until you press **Show** on the “Results updated (rev N):” notice.

## Analyse as

Choose an analyser in the Inspector's **Analyse as** selector. The list comes from the run's saved mode
settings and the currently installed, enabled key-up plug-ins. Modes set to Off are excluded. Choosing
**Automatic** queues the removal of a saved choice. The **analysed as** badge gives the applied analyser name.

A **Pending** badge marks each changed key-up in the Inspector and list. The bar counts distinct changed
key-ups across the whole revision, including rows outside the current filter. A correction replaces the
pending choice. Picking the saved value again removes the change. **Discard** restores all saved values
without submitting a job. **Re-analyse** in the bar sends one request for all changes. The results,
audio and applied badges stay on the displayed revision until **Show**. While choices are pending,
the bar replaces the full-run Re-analyse action. Manual span edits, **Test again**, **Restore** and
individual analyser re-runs are unavailable. If another device publishes new results first, discard the
old draft before pressing **Show** and make any needed choices on the new revision.

On a phone the bar follows you between the Inspector and list. The browser keeps the draft in session
storage for this tab, run and revision. Reloading and reopening that revision restores it. If storage
is unavailable the bar warns that leaving will lose changes. An unsuccessful submission leaves choices
available for correction or discard. If a job notification is missed, the bar checks the run's analysis
status and the choices in the published revision. An interrupted job leaves the draft available for retry.
A different revision never inherits the draft.

**Show** opens the selected key-up in the new revision. A manual key-up's choice follows its saved ID
even if its span moves. An automatic key-up's choice follows its capture bounds when they can be matched.
See [analysis of saved edits](../analysis/keyup-edits.md) for the matching rules and API.

## Manual spans

**Mark key-up** shows the capture lanes beside the Results panel on desktop and below the list on a phone.
The overview remains above the Results tabs. The instruction is “Drag or tap twice on a plot, or enter the
start and end in seconds.” Both plots show the draft. Press **Add key-up** to submit it, then **Show** to open
the resulting row with its **manual** badge.

In that row's Inspector, **Edit span** opens the saved bounds for adjustment. **Save span** submits the new
bounds and **Show** reopens the edited row. **Remove key-up** queues removal and **Show** clears the selection.
**Cancel** closes the span form.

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

| When | Manual span | Analyse as |
| --- | --- | --- |
| Submitting | `Submitting key-up change…` | |
| Queued | `Analysis queued. Press Show when results are ready.` | `Analysis queued. Press Show when results are ready.` |
| Busy | `An analysis is already running. Wait for it to finish.` | `An analysis is already running. Wait for it to finish.` |
| Stale | `Results changed. Show the latest results and try again.` | `Results changed. Show the latest results and try again.` |
| Unfinished | `Wait for the recording and analysis to finish before editing key-ups.` | `Wait for the analysis to finish before choosing a mode.` |
| Other conflict | `Results are not ready. Show the latest results and try again.` | `Results are not ready. Show the latest results and try again.` |
| Request failed | `Could not save the key-up change. Try again.` | `Could not change the analyser. Try again.` |
| Analysis failed | `Analysis failed. Try again.` | `Analysis failed. Try again.` |

The manual editor shows the server's span error for a 422 response with an `error` field. Examples include
`Choose a start and an end in capture time.`, `The marked span is outside the capture.`,
`The marked span must cover whole 10 ms windows within the recorder segment.`,
`The marked span crosses a recorder gap.` and `The marked span overlaps a manual key-up.`
The route uses `Could not read the capture.` if it catches an exception with an empty message.
The pending bar shows `That analyser is not available for this key-up.` for a 422.
A network failure while listing analysers shows `Could not load analysers. Try again.`

The review panel in `web/views/results.js` owns the marking and the selection after **Show**.
`web/views/analyse-as.js` manages the pending choices and bar. `web/views/span-editor.js` supplies the shared fields. `web/views/inspector.js` owns the selector and manual
edit controls. See the [results guide](../../guide/review-results.md#mark-a-missed-key-up) for the walkthrough.
