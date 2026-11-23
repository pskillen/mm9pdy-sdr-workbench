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
- On the Bench, a `screen-log` field shows the **screen-log panel** in place of a text box (below). Its rows and
  marks are in [reviewing a screen log](review.md).
- On a phone the step's main button is **Open camera**: the live **capture sheet** (zoom, tap to focus, one big
  Capture button) and a phone **Review** with **Submit log** take the place of the panel. See
  [the phone capture sheet](capture.md).
- The Demo project's timeline "Demo: copy a radio's log from its screen" (`demo-screens`) is a prompt and one such
  step, to try the panel with the demo reader.

```json
{"id": "log", "block": "input", "bind": "run", "text": "Type the log from the radio's screen",
 "fields": [{"name": "dpmr_log", "type": "screen-log", "screen": "d890-list@1"}]}
```

## The panel on the Bench

The panel runs on the desktop, and on a phone behind the camera and review sheets below (on a phone the thumbnails
are 84 × 64, rows, buttons and targets are 44 px, and nothing scrolls sideways). Top to bottom:

- **Who line.** "📱 Phone is capturing · 3 screens · screen 3 reading…", from the newest photo's device and how
  many photos are being read; "No screens yet" before the first.
- **Strip.** One thumbnail per photo, newest on the right, with its row range (`1–4`) and a mark: ✓ read, … reading,
  ✎ read with a row of it edited, ! not read. A click opens the photo large in the figure pop-up (pinch and drag on a
  phone).
- **Add photo…** takes a JPEG or PNG from disk, such as the phone's own camera photo or a screenshot; anything else is
  refused with "Use a JPEG or PNG photo". The photo opens in the **aligner**, a dialog with the preset's screen
  outline (ignored bands hatched, the rows region outlined, rows ruled at their pitch) drawn over it. The photo opens
  filling the outline; drag it, scroll the wheel, pinch with two fingers, press **−** and **+** or use the arrow keys
  (Shift for bigger steps) and **+** / **-** until the radio's LCD sits in the box, then **Add**. Escape or
  **Cancel** closes it. The page re-encodes the photo to at most 1920 px on its long edge as a JPEG (quality 0.85)
  and uploads it with the outline's rectangle in that picture (`sx sy sw sh fw fh`). A box that hangs over the
  photo's edge is not sent: the dialog says "The screen's outline does not fit in the photo". A second tap on Add does
  nothing.
- **Undo last** and **Clear…**. Clear asks "Clear 3 screens?" and says "Their photos are deleted."; Undo and Clear
  delete the photo files.
- **Rows.** One editable line per merged row, saved when you leave it or press Enter. Edits from two devices merge per
  row: if another device changed the same row first, yours is not applied, the row shows the other text and says
  "Changed on another device". **Drop** removes a misread row; it stays in the list as "Dropped" with **Restore**.
  **Edit as plain text** swaps the rows for one box holding the whole log; it keeps every keystroke, saves after a
  pause and when you leave it, and **Back to rows** returns to the rows (asking "Discard typed text?" first if the
  box holds something the rows do not).
- **Reader line.** With no reader it reads "No reader is set up: type the rows" and the text box opens by itself.
  `--demo` uses the demo reader; set your own in `config.json`. When the Claude API reader is on, the line is
  **"Read by the Claude API: photos leave this computer"**. See [readers](readers.md). A photo the reader could not
  read, or that took longer than 30 s, shows "Not read" with **Read again** (not offered when no reader is set up).
- **Submit** (Enter) sends the log once there is text. A row read two ways (`choices`) blocks it with "Row 2 was read
  two ways: pick one before you submit" until you tap a reading, edit the row or type the log as plain text. Submit
  first waits for any edit still being saved, so pressing it straight after typing in a row sends the edit.
  **Skip** and **Redo** on a step with photos ask "This step has 3 screens. Skip anyway? The photos stay in the run
  folder." (**Skip anyway** / **Keep it**).

## On a phone

On a phone the step card's main button is **Open camera** while the draft has no text and **Review** once it has;
Submit is in Review, not on the card. **Open camera** opens the [capture sheet](capture.md) (the camera starts only from
that tap), **Review ▸** the phone's rows editor with **Submit log**, and **‹ Step** closes either, keeping the draft.
With no live camera (a page that is not secure, no camera API) Capture becomes **Take a photo**: the phone's camera
app, then the same aligner as **Add photo…**. The sheets and the panel edit the same draft, so a desktop browser sees
every shot as it arrives.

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
  `{"drop": false, "rev"}` brings it back (a blank text edit still only undoes your wording). The field view lists
  them in `dropped` (badges) and `dropped_rows` (`{badge, rev}`, the `rev` the restore must send). Rows the reader
  could not number appear in `unnumbered` on the field view. Rows cut at the preset's `max_chars` are flagged, nothing more. The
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
  30 s; the shot then says `Not read: it took too long`. Engines: `off` (default), `fake` (demo), and `anthropic`
  (Claude API, opt-in). Details and setup: [readers](readers.md).

All routes need the token (and a matching Origin for a browser's POST, PATCH and DELETE). `{uid}` is a step uid such as
`copy-log#1`, sent URL-encoded; `field` names a `screen-log` field of that step.

| Route | Does |
| --- | --- |
| `POST /api/runs/current/steps/{uid}/shots?field=&client_id=&sx=&sy=&sw=&sh=&fw=&fh=&zoom=&device=` | Upload one `image/jpeg` (the whole frame, at most 8 MB). `sx sy sw sh` is the screen rectangle and `fw fh` the frame size, in frame pixels. A repeated `client_id` returns the shot already kept. |
| `DELETE /api/runs/current/steps/{uid}/shots/last?field=` | Undo last: the newest shot and its file. |
| `POST /api/runs/current/steps/{uid}/shots/clear?field=` | Clear every shot and file; body `{"rev": n}`. |
| `PATCH /api/runs/current/steps/{uid}/shots/rows?field=` | One row `{"badge", "text", "rev"}`, drop `{"badge", "drop", "rev"}`, or the whole text `{"plain", "rev"}`. |
| `POST /api/runs/current/steps/{uid}/shots/{id}/read?field=` | Read a shot again. |
| `GET /api/runs/current/inputs/{uid}/{field}/{id}.jpg` | The frame (also under `/api/runs/{project}/{run}/inputs/...`); `no-store`. `?part=rows` returns a server crop of the rows band when the reader extra is installed. |
| `POST /api/runs/current/steps/{uid}/input` | Submit, with `"shots": {"<field>": {"rev": n}}` beside `values`. |

The files are described in the [run folder](../../reference/run-folder.md).

## Known gaps

- A photo from disk, or from **Take a photo**, is recorded with zoom `1.0`, because the upload's `zoom` field does not
  accept a "photo" value.
- The aligner's pinch (synthetic pointer events) and the capture sheet's pinch and tap-to-focus (touch points and a
  fake camera, plus the focus point's mapping in Node) are covered by tests; they have not been tried on a real
  phone's touch screen and camera yet. A shot lost to a
  closed tab while it waited to send is not recovered: the queue is in memory only.
- A digitally zoomed shot is cropped on the phone, so its photo is smaller than the camera's frame; the record says
  zoom `2.0`, not that the zoom was digital.
- There is no auto-capture, screen detection or perspective correction, and no torch button.
- The optional **Claude API reader** needs the `[reader]` extra, a config switch and your API key in the server's
  environment; you turn it on yourself on the real bench. A **local reader** on the machine is not built yet.
  `GET /api/runs/current/steps` does not list `screen_drafts` or `screen_orphans`.
- Only `d890-list@1` ships. Its numbers were measured on the emulator (stock V1.05), not from a photo of the real
  screen. The M17 Log screen's badges are inferred from the firmware code, not measured.
- The Catalog's drawing is a diagram of the preset's boxes, not a photo.
