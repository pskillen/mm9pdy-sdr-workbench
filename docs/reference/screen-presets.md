# Screen presets

A **screen preset** describes one radio screen layout so a photo of that screen can be turned into text. It says
which parts of the screen to ignore (a title bar, soft keys), where the log rows are, and how they are spaced. A
timeline `input` field of type `screen-log` names a preset; see [project format](project-format.md).

All numbers are **screen pixels** of the radio's own display, not photo pixels: the origin is the top-left corner of
the screen, `x` grows to the right and `y` downwards.

## Where a preset comes from

`name@N` (for example `d890-list@1`) is a **built-in** preset that ships with the workbench, one file per version in
`src/workbench/builtin/screen-presets/<name>@<N>.json`. A plain id (for example `my-radio`, matching
`^[a-z0-9][a-z0-9_-]{0,63}$`) is a preset the project declares under `screens` in `project.json`:

```json
"screens": {
  "my-radio": {
    "label": "My radio log list",
    "size": [128, 64],
    "regions": [{"name": "rows", "box": [0, 8, 128, 48]}],
    "rows": {"count": 4, "pitch": 12, "first_y": 8, "max_chars": 20}
  }
}
```

A built-in is never edited in place once shipped: a change to its numbers is a new version (`d890-list@2`), so a
project that names `d890-list@1` keeps meaning the same thing.

## Format

| Field | Type | Notes |
| --- | --- | --- |
| `label` | text | A name for the Catalog and for people. |
| `size` | `[width, height]` | The screen in pixels, each 1 to 2048. |
| `ignore?` | `[{name, box}]` | Parts of the screen to leave out: a title bar, soft keys. |
| `regions` | `[{name, box}]` | At least one. The areas that hold the log rows. |
| `rows?` | `{count, pitch, first_y, badge?, max_chars}` | `count` 1 to 20 rows, `pitch` pixels from one row to the next, the first row starts at `first_y`, up to `max_chars` characters each. `badge` is `{box_w}`, the width of the numbered badge column at the left of each row. |
| `hint?` | text | One sentence describing the screen, for the reader of the photo. |
| `sample?` | `[[badge number or null, text], ...]` | What a demo or test reader returns for this screen: about a dozen rows. |

A `box` is `[x, y, w, h]` (four whole numbers; `x` and `y` at least 0, `w` and `h` at least 1); the object form
`{"x": 0, "y": 0, "w": 160, "h": 18}` is accepted too.

## What `validate` checks

- the shape above (a wrong box, `count` over 20, a missing `regions`);
- every `ignore` and `regions` box lies inside `size`;
- the rows (`first_y` to `first_y + count * pitch`) lie inside one region, and the badge is narrower than that region;
- every `screen-log` field names a preset that resolves: a built-in reference or an id under `screens`.

Each problem names where it is and how to fix it.

## Built in: `d890-list@1`

The AnyTone D890's menu-list log screens: a 160 by 128 pixel display.

| Part | Box (`x, y, w, h`) |
| --- | --- |
| Ignore: title bar | `0, 0, 160, 18` |
| Ignore: soft keys | `0, 114, 160, 14` |
| Region: rows | `0, 18, 150, 96` |

Four rows, 22 pixels apart, the first at `y = 18`; each starts with a numbered badge 20 pixels wide, then up to 15
characters. The preset also carries a 12-row `sample` of a typical log.

The Catalog's **Screen presets** section lists the field types and every built-in preset, with a drawing of the
layout made from these boxes.
