# Screen logs

**Status:** In progress

Some radios show their debug logs only on their own screen. A **screen log** is a timeline `input` field of type
`screen-log`: the owner records what the radio's log screens show, and a test reads it as `input.<name>` like any
other typed answer. The field names a **screen preset**, the description of one screen layout in screen pixels: what
to ignore (title bar, soft keys), where the log rows are, how far apart they are and how many characters fit.

## Today

- The `screen-log` field type in an `input` step, with `screen` naming a preset.
- Screen presets: the built-in `d890-list@1` (the AnyTone D890's menu-list log screens, up to four numbered rows,
  about 16 characters visible each), and a project's own under `screens` in `project.json`. The format is in
  [screen presets](../../reference/screen-presets.md).
- `sdr-workbench validate` checks every preset (boxes inside the screen, rows inside their region, the badge and text start inside a row) and that each
  `screen-log` field names a preset that exists, with a fix for each problem.
- The [Catalog](../catalog/README.md)'s **Screen presets** section lists the field types and the built-in presets,
  with a drawing of each layout.
- A `screen-log` field is answered by typing, in the step card's larger text box (6 rows), up to 8000 characters (a
  D890 dPMR log is about 830). Trailing spaces are trimmed per line and lines are kept.

```json
{"id": "log", "block": "input", "bind": "run", "text": "Type the log from the radio's screen",
 "fields": [{"name": "dpmr_log", "type": "screen-log", "screen": "d890-list@1"}]}
```

## Shots, the draft and the reader

A **shot** is one photo of the radio's screen: a JPEG of the whole camera frame plus the rectangle where the screen
sits in it. A browser uploads shots for the active step's `screen-log` field; the server keeps them, the page only
shows them.

- **The draft is on the server and shared.** Each (step, field) has one draft, saved in the run folder after every
  change (`draft.json`) and published to every browser as the `screens` state part: the shots, the rows read from them
  (merged by row number, or by overlapping lines for a preset without row numbers), the gaps between row numbers, the
  text, and the reader in use. The part is `null` when the active step has no `screen-log` field. It carries URLs
  and rows, never image bytes.
- **Merging.** A row number read twice with the same text is one row; read two ways, it shows the first reading and
  offers both as `choices`. An owner's edit of a row wins over any reading, and so does a whole text typed as plain
  text. Drop a misread row with `{"badge", "drop": true, "rev"}`; it leaves the merged `rows` and `text` until
  `{"drop": false, "rev"}` brings it back (a blank text edit still only undoes your wording). Rows the reader could not
  number appear in `unnumbered` on the field view. Rows cut at the preset's `max_chars` are flagged, nothing more. The
  logged text keeps each row's number at the start of its line (`3 > 20 30`).
- **Revisions.** Every change to a draft, a finished read included, raises its `rev`. Submit or Clear that saw an older
  draft `rev` is refused with "A new screen arrived; check it first". A row edit is checked against that row's own
  `rev` ("Changed on another device"), not the draft's.
- **What happens to the photos.** *Undo last* and *Clear* delete the photo files; Clear also drops your row edits and
  typed plain text. *Skip*, *Redo*, *Abort* and the step
  moving on never do: Skip and Redo on a step with shots ask first (409, `fields.discard = "confirm"`; send
  `{"discard": true}` to go ahead) and the draft is closed as `abandoned`, its photos kept. A photo that arrives after
  its step has finished is kept under `orphans/` and refused with `kept: true`. A photo for a step that has not started
  yet is refused with "This step has not started yet." and is not kept. After a crash the next start closes any
  open draft as abandoned and marks reads that never finished as failed.
- **Limits.** At most 40 shots per field per attempt, 400 per run, 8 MB per photo, 8000 characters of merged text at
  Submit (not while drafting). Photos are stored in the run folder, so they count against the disk cap.
- **Readers.** A reader turns one shot into rows, in the background: a step never waits for it. The lane gives up after
  30 s; the shot then says `Not read: it took too long`. Today there are two.
  `off` (the default) reads nothing, so shots are kept and the rows are typed. `fake`, which `--demo` uses when
  `screen_reader` is not set, answers with the preset's sample rows, four to a shot (0.8 s in the demo), with one
  doubtful character and the `cut` mark so a page can show both. Set it in `config.json`:
  `"screen_reader": {"engine": "fake", "delay_s": 0}` (engines `off` and `fake`; `delay_s` for `fake` only).

All routes need the token (and a matching Origin for a browser's POST, PATCH and DELETE). `{uid}` is a step uid such as
`copy-log#1`, sent URL-encoded; `field` names a `screen-log` field of that step.

| Route | Does |
| --- | --- |
| `POST /api/runs/current/steps/{uid}/shots?field=&client_id=&sx=&sy=&sw=&sh=&fw=&fh=&zoom=&device=` | Upload one `image/jpeg` (the whole frame, at most 8 MB). `sx sy sw sh` is the screen rectangle and `fw fh` the frame size, in frame pixels. A repeated `client_id` returns the shot already kept. |
| `DELETE /api/runs/current/steps/{uid}/shots/last?field=` | Undo last: the newest shot and its file. |
| `POST /api/runs/current/steps/{uid}/shots/clear?field=` | Clear every shot and file; body `{"rev": n}`. |
| `PATCH /api/runs/current/steps/{uid}/shots/rows?field=` | One row `{"badge", "text", "rev"}`, drop `{"badge", "drop", "rev"}`, or the whole text `{"plain", "rev"}`. |
| `POST /api/runs/current/steps/{uid}/shots/{id}/read?field=` | Read a shot again. |
| `GET /api/runs/current/inputs/{uid}/{field}/{id}.jpg` | The frame (also under `/api/runs/{project}/{run}/inputs/...`); `no-store`. |
| `POST /api/runs/current/steps/{uid}/input` | Submit, with `"shots": {"<field>": {"rev": n}}` beside `values`. |

The files are described in the [run folder](../../reference/run-folder.md).

## Known gaps

- The page has no screens yet: nothing in the browser takes or shows a photo, so a `screen-log` field is still
  typed there. The routes above are what the page will use. `GET /api/runs/current/steps` does not list
  `screen_drafts` or `screen_orphans`.
- The only readers are `off` and the demo reader; nothing reads a real photo yet, and a preset is not yet used to cut
  a photo into rows.
- Nothing yet checks the textarea above the fold on the Bench at 1440 x 900 beyond the browser test that it renders and submits.
- Only `d890-list@1` ships. Its numbers were measured on the emulator (stock V1.05), not from a photo of the real
  screen. The M17 Log screen's badges are inferred from the firmware code, not measured.
- The Catalog's drawing is a diagram of the preset's boxes, not a photo.
