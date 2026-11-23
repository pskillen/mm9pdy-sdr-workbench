# Results table

**Status:** In progress

The **results table** replaces the hand-filled bench sheet. It has one row for each combination of the project's
`group_by` tags and shows, per row, how many sends there were, how many were heard, how many decoded, the counts of
what the owner typed, and the worst verdict. It is a **result**: it lives in the analysis revision as
`analysis/rev-N/table.json` (so it follows the same rules as every other result: immutable, announced by Show, never
changing under the owner's hands) and is exported as `export/table.csv`.

## Configuring it

`project.json` carries `results_table` (see the [project format](../../reference/project-format.md)):

```json
"results_table": {
  "group_by": ["radio", "kind", "rate", "length", "irq"],
  "columns": ["sent", "on_air", "decoded",
              {"id": "rx_good", "label": "Good", "count": "input.rx == \"Good\""},
              {"id": "rx_bad",  "label": "Bad",  "count": "input.rx == \"Bad\""},
              {"id": "rx_drop", "label": "Drop", "count": "input.rx == \"Drop\""},
              "verdict"]
}
```

`sdr-workbench validate` checks each `count` like a test expression (it must parse, and the tags, input fields and
analysers it names must exist).

Without a `results_table` the table groups by every declared tag that any key-up carries (in the order `tags`
declares them) with `sent`, `on_air`, `decoded` and `verdict`. A free run whose key-ups carry no tags has no groups,
so the page keeps its plain list.

## Columns

| Column | Value in a row |
| --- | --- |
| `sent` | The sum of `expect.keyups` over the **done** `prompt` steps whose tags at their start match the row. A skipped step, and an attempt a Redo set aside, are not done, so they do not count. A send nobody heard still counts, which is the point. |
| `on_air` | Key-ups in the row that are not superseded. |
| `decoded` | Key-ups in the row whose `fsk2` decode has a CRC that passed. |
| `verdict` | The worst key-up verdict in the row, with the counts behind it as the chip's tooltip. Run-scope votes are not part of it. The order is `pass`, then `unrated`, then `warn`, then `fail`, as in the key-up roll-up; a row with no key-ups is `unrated`. |
| `{id, label, count}` | Key-ups in the row for which the [expression](../../reference/expressions.md) `count` holds. It reads `tags.x`, `input.x` and `<analyser>.<value>` like a threshold test. A key-up for which a name is missing (nothing was typed, the analyser has no result) does not count. An expression that does not parse counts nothing and the column header shows `!` with the reason. |

A key-up that lacks one of the group-by tags goes in a row where that tag reads `—`. Rows are ordered by the first
time each combination appears (its first key-up or its first done send). A row that was sent but never heard
(`on_air` 0) still has its row. The last row, **All rows**, adds each count column and takes the worst verdict
overall.

## Superseded key-ups

A Redo sets aside the key-ups of the attempt it replaces. They stay in the revision, but the tests give them no vote
and the table leaves them out of every count. The **All key-ups** list shows them greyed, with `attempt 1 (redone)` and
a **Restore** button. Restore (`POST /api/runs/{project}/{id}/keyups/restore {t0}`) puts the key-up back and queues a
tests-only pass over the run's current revision (a new revision, no analyser runs again); the votes and the table
are recomputed and the page offers the new revision with Show.

## `table.json` and `table.csv`

`table.json` is `{rev, timeline, group_by, columns: [{id, label, error?}], rows: [{key, cells, keyups, verdict, counts}],
totals: {cells, keyups, counts}}`. `key` maps each group-by tag to the row's value; `cells` holds every column by id;
`keyups` lists the numbers of the row's non-superseded key-ups; `counts` is `{pass, unrated, warn, fail}`. A table
that could not be built has `error` and no rows; it never stops the revision from being written.
`GET /api/runs/{project}/{id}/revs/{rev}/table` serves it (404 for a revision made before tables existed).

`export/table.csv` has a `tag_<name>` column for each group-by tag, then one column per table column by its `id`,
one row per table row, and a last row whose first tag cell is `total`. Counts are numbers and `verdict` is the status
word. It is rewritten with every revision; for a revision with no `table.json` the file is removed.

## On the page

When the revision has a table with group-by tags, the Results region gets three tabs:

- **By tag** (the default for a run that walked a timeline; a free run with tags opens on All key-ups): the table with a sticky header and a totals row. Click a row (or press Enter on it) to
  choose it: its key-ups appear as **tiles** under the table (number, verdict colour and what was typed), and on a
  desktop the first one opens in the Inspector. A tile opens its key-up. On a phone the table scrolls sideways with
  the row names pinned, and choosing a row shows its tiles without leaving the list.
- **All key-ups**: the key-up list. When a row is chosen the list shows only that row's key-ups, with a chip and
  **Show all key-ups**.
- **Steps**: the run's step instances with their times on the capture clock and statuses (read from `run.json`).

A new revision never changes what is open: the chosen row is found again by its tag values after Show.

## Known gaps

- A row appears only once a send or a key-up reached it; rows planned but not yet reached are not listed.
- Repeat and table loops in timelines, and tables that compare runs, come later.
- The Steps tab reads `run.json` when it is opened, so it shows the run as it is now, not as it was at the revision.
