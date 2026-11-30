# Runs library

Every run the workbench has recorded, in one list: **Runs** on the desktop tab bar and the phone's bottom tabs. You
can search it, name and annotate a run, open a past run in the Results and Inspector, analyse it again, download its
files and delete it. The numbers behind a row are the run's own `run.json`; the library never reads results bodies
except to count key-ups.

## The list

| Column | Source |
| --- | --- |
| Started | `started`, in the browser's local time |
| Label | `label`; click it to rename. Enter or leaving the field saves, Escape backs out. At most 200 characters |
| Length | `seconds` |
| Key-ups | The count in the current revision's `summary.json` (read once per revision) |
| Size | The whole run folder on disk (IQ, analysis revisions, clips, exports), not only `iq.u8` |
| Results | `rev N` (with **provisional** when it is a mid-run pass), **not analysed**, **recording**, **interrupted**, or **stopped with an error** |

A phone shows one card per run with the same facts and actions. The newest run is first. **Search** matches every
word you type against the label, the notes, the run ID and the frequency (`433.4`, `433.400 MHz`). The **This
project** / **All projects** switch sends `?project=`; until projects exist (the default project is the only one)
both lists are the same.

The gauge under the search box shows the disk used by runs against the cap (`disk_cap_bytes`, 10 GiB by default),
one colour per project, and how much room the disk itself has left.

## Actions

- **Open** loads the run's current revision into the same Results and Inspector panels the Bench uses, under the run
  header, which names the run (`project › kind › label`) and reads "Viewing run ..., not live". The address is `#/runs?open=<project>/<id>`, so it can be bookmarked.
  Nothing here follows the recorder. If a newer revision arrives for the run (a **Re-analyse**), the bar offers
  **Show**; until then the list, the open key-up and a playing clip stay as they are. **All runs** returns to the list.
  The header holds **Re-analyse this run**, which acts on the run it names. A run from a project other than the
  selected one is framed in amber ("Viewing a run from another project") with **Switch to <project>**, disabled while
  a run records.
- **Re-analyse** (**Analyse** for a run never analysed) sends `POST /api/runs/{project}/{id}/analyse`. The row shows
  the phase and percentage from the analysis `job` messages. It is disabled while the run records or an analysis of
  it is waiting.
- **Notes and files** opens a row under the run with the notes (4000 characters, saved with **Save notes**) and the
  downloads: `results.json`, `keyups.csv`, `power_snr.csv`, `table.csv`, the IQ capture and `run.json`. The export files
  appear once the run has been analysed, and the IQ capture is hidden while the run records.
- **Delete** asks first, naming the run and its size. **Clear all...** asks you to type `delete all` and always
  clears every run in the scope (the project switch), never only those a search shows; its dialog says how many.

## Deleting

Deletion is never silent and never quiet about why it was refused.

- `DELETE /api/runs/{project}/{id}` needs the body `{"confirm": true}`; without it the answer is 400 and nothing
  is removed.
- `POST /api/runs/clear` needs `{"confirm": "delete all"}` (exactly that phrase) and may carry `{"project": "..."}`
  to clear one project.
- A run that is recording cannot be deleted (409), nor can one that is being analysed or is waiting to be. Clear all
  refuses (409) and removes nothing if any run in scope is in that state.
- After a delete the controller points "the last run" at the newest one left, so the Bench never reads a folder that
  is gone. A browser showing a deleted run drops it from Results.

## HTTP

All routes need the pairing token (cookie, or `Authorization: Bearer`) like every other route.

| Route | Does |
| --- | --- |
| `GET /api/runs?project=&q=` | Summaries, newest first |
| `PATCH /api/runs/{project}/{id}` | `{label?, notes?}`; 422 when too long or any other key is sent; returns the summary |
| `DELETE /api/runs/{project}/{id}` | See above. 204 |
| `POST /api/runs/clear` | See above. `{removed: N}` |
| `GET /api/disk` | `{cap, used, free, volume_free, by_project}`. `free` is the room left under the cap; `volume_free` is what the disk has |

A summary is `{project, id, kind, project_name, timeline, label, notes, state, error, started, stopped, seconds, bytes, disk_bytes,
frequency_hz, keyups, current_rev, provisional, verdict}`. `bytes` is the IQ capture, `disk_bytes` the whole
folder, `keyups` and `current_rev` are null before the first analysis, and `verdict` is null until run verdicts
exist. `project_name` is the project's name as the run recorded it (its id when the run has no
snapshot); `timeline` is `{id, name}` for a guided run (both null for a run from before the field existed) and null for
a free run. Every ID is checked as a slug and every folder through `workbench.store.paths.inside()`; a link in the runs
folder is never listed, followed or deleted.

## Other browsers

A rename, delete or clear publishes a `library` message (`{change: "edit" | "delete" | "clear", runs: [...]}`) on
the WebSocket. Open Runs lists refresh when they hear it, when a run starts or stops and when an analysis ends.
The message carries no results, and the Results and Inspector never read it.

## Code

`src/workbench/store/runs.py` (`search`, `summary`, `delete`, `clear`), `src/workbench/server/routes_library.py`,
`web/views/runs.js`, `web/library.js`, `web/format.js` (sizes and lengths). `ReviewPanels` in `web/views/results.js`
is the Results and Inspector pair both the Bench and Open use. Checks: `tests/test_library.py`,
`tests/e2e/test_runs_view.py`; screenshots with `scripts/demo_shot.py runs-library` and `runs-open`.

## Known gaps

- Run verdicts are not in the list yet (`verdict` is always null), and neither are timelines.
- The project switch has one project to choose from.
- A label edit changes `run.json` but not a `results.json` already written, which keeps the label from the
  last analysis until the next one.
- Sizes use 1024-byte steps and the labels KB, MB and GB, while the state band prints the cap as GiB.
- No sorting by column, and no selecting several runs to delete.
