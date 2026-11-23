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

## Known gaps

- Photo capture and reading are not built yet: there is no camera, upload or reader, so a `screen-log` field is
  typed, not photographed.
- Nothing yet checks the textarea above the fold on the Bench at 1440 x 900 beyond the browser test that it renders and submits.
- A preset describes a layout; nothing yet uses it to cut a photo into rows.
- Only `d890-list@1` ships. Its numbers were measured on the emulator (stock V1.05), not from a photo of the real
  screen. The M17 Log screen's badges are inferred from the firmware code, not measured.
- The Catalog's drawing is a diagram of the preset's boxes, not a photo.
