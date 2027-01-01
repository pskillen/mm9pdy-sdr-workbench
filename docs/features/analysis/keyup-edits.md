# Analyse saved key-up edits

`analysis/keyup_edits.py` stores one analyser choice per key-up identity and the manual spans for a run.
`analysis/worker.py` stages analysis revisions. `server/analysis_lane.py` publishes an edit and its new
revision pointer together in `run.json`, then refreshes exports. A failed edit job leaves the previous
saved edits and current revision in effect. See the [run folder format](../../reference/run-folder.md#saved-key-up-edits).

## Analyse as

The worker copies the pinned revision to staging once and reconstructs each changed key-up from the stored
capture geometry and IQ. It runs the chosen analyser for each of those key-ups. Built-in modes that support
Expect use it for the chosen analyser. When switching or clearing a choice, the former analyser runs
for that key-up using the project's mode setting. The worker carries other key-ups' results and artifacts
forward and rebuilds the summary, tests, table and exports once for the whole batch. If an older revision's capture bounds cannot
be recovered, run a full **Re-analyse** first.

On full re-analysis, a manual choice follows the manual ID. A detected choice first looks for the exact
saved segment and sample span. Failing that, the worker looks for a unique one-to-one match in the same
segment with overlap greater than half of each span. Choices on suppressed detections and choices
without a match stay saved and unapplied, with a notice in the revision.

## Manual spans

Adding, moving or removing a span runs detection again at the base revision's threshold. The worker
merges saved spans with detection before measuring, binding timeline inputs and evaluating tests.
Each detection that overlaps a manual span is suppressed. The remaining detections keep their numbers
and the manual numbers start after the highest raw detection number. Rows are ordered by capture time.
A move keeps the manual ID and its analyser choice. Removal also removes that manual key-up's choice.

The worker reads built-in analyser and detector options from the run's project snapshot on every pass.
Changes to those options in the project apply to new runs. The [Results Review workflow](../results-review/keyup-edits.md)
describes how to edit and show the new revision.

## Edit API

All requests require authentication. Each path also has a `/api/runs/current` alias in place of
`/api/runs/{project}/{run}`. Submit the positive integer `base_rev` from the newest finished revision.
The server checks that pin before queuing the job and again before publication. The analyser listing
also requires the current finished revision, named by `{rev}`. Span input and returned bounds use seconds
on the capture clock.

| Method | Path | JSON body | Accepted response | Route errors |
| --- | --- | --- | --- | --- |
| GET | `/api/runs/{project}/{run}/revs/{rev}/keyups/{n}/analysers` | | 200 `{"analysers":["fm",…]}` | 404 unknown run or key-up, 409 stale or unfinished revision, 422 invalid path input |
| GET | `/api/runs/{project}/{run}/keyups/analyse-as` | | 200 `{"busy":false,"rev":2}` for the run's analysis lane reservation and published revision. | 404 unknown run |
| PUT | `/api/runs/{project}/{run}/keyups/analyse-as` | `{"base_rev":1,"changes":[{"number":1,"analyser":"fm"},{"number":3,"analyser":null}]}`. Send at least one change and at most one per key-up. | 202 for one job and one revision, as below | Same as the single-choice route. Invalid changes reject the whole batch. |
| PUT | `/api/runs/{project}/{run}/keyups/{n}/analyse-as` | `{"base_rev":1,"analyser":"fm"}`. Use `null` for `analyser` to clear. | 202 `{"queued":true,"provisional":false}` | 404 unknown run or key-up, 409 busy, stale or unfinished, 422 invalid input or unavailable analyser, 503 lane unavailable |
| POST | `/api/runs/{project}/{run}/manual-keyups` | `{"base_rev":1,"t0":0.1,"t1":0.3}` | 202 `{"queued":true,"provisional":false,"manual":"<id>","t0":0.1,"t1":0.3}` with the snapped times | 404 unknown run, 409 busy, stale or unfinished, 422 invalid input or span, 503 lane unavailable |
| PUT | `/api/runs/{project}/{run}/manual-keyups/{manual_id}` | `{"base_rev":1,"t0":0.1,"t1":0.3}` | Same as POST | Same as POST, with 404 also for an unknown manual ID |
| DELETE | `/api/runs/{project}/{run}/manual-keyups/{manual_id}` | `{"base_rev":1}` | 202 `{"queued":true,"provisional":false}` | 404 unknown run or manual ID, 409 busy, stale or unfinished, 422 invalid input or saved edit state, 503 lane unavailable |

An unauthenticated request returns 401. Route errors use `{"error":"…"}`, with a `reason` on 409
(`busy`, `stale`, `unfinished`) or 503 (`unavailable`). Typed request validation uses the framework's
422 `detail` response. A 202 means the job is queued. Follow the run's job status on the socket and fetch
the new revision after its results notification.

## Combined edits

Authenticated `POST .../keyups/preview` and `PUT .../keyups/edits` take the same draft under either run prefix.
Send `base_rev`, a 32-character lowercase hexadecimal `draft_id`, and the relevant fields below.

| Field | Contents |
| --- | --- |
| `changes` | Existing row choices as for Analyse as |
| `marks` | Array of `{id, new, t0, t1, analyser?}`. New marks use fresh 32-character lowercase hex IDs. |
| `remove` | Array of saved manual IDs |
| `detector` | `{gap_ms, minimum_ms, whole_capture, threshold_db}` for this run |
| `detected` | Array of `{span, analyser}` using exact sample spans returned by the preview |

Preview returns capture seconds, proposed bounds, notices, available modes and current and default settings.
It groups the original hot flags using the worker's grouping function. For old revisions, changed thresholds
or a switch away from whole capture, a detector-only pass supplies missing evidence. The server keeps up to
three such packed traces in memory. No preview writes files. PUT validates the draft again, then queues one
full worker pass (202). Publication records `analysis.draft_id` alongside the new pointer, also available from
the Analyse as status route. A stale draft gets 409. Invalid marks or choices get 422. Choices alone continue
to use the targeted batch route. Explicit built-in choices can override Off on one key-up only.
