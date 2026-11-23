# Results actions

**Status:** Done

An [action](README.md) whose project entry has `results: {name, path}` is a **results action**: a tool that could not
be an analyser (it needs its own Python, working folder or flags) runs as a step and writes a results file into the
run folder. The workbench reads the file, checks it, keeps it in the analysis revision and shows it as a card. The file
format, limits and every error message are in [the results file](../../reference/results-file.md); this page is how the
pieces fit.

## Flow

1. **Start.** `prepare_action` fills the project's `results.path` like any argument and records
   `results: {name, path}` in the step's `action` record in `run.json` (`path` is null with an `error` when it cannot
   be filled in).
2. **Exit.** `RunEngine._action_exited` records the exit as for any action, then, for a results action, saves the run
   and asks the analysis lane for a new revision: a tests-only one when the run already has a revision, a full one
   otherwise. While the run is still recording nothing is asked; the analysis that follows the recording picks it up.
3. **Pick-up.** `workbench.analysis.external.collect` reads `run.json`: for each results name, the **newest finished
   run of its action** counts (a Redo's newer file wins). An action that exited 0 has its file read with
   `load_results_file`; any other end is an error record with the reason. A record the previous revision already holds
   for the same run of the action is kept as it is, so Re-analyse and tests-only passes never read the file again, and
   never run the action.
4. **Write.** Each record is written to `analysis/rev-N/external/<name>.json`, and the revision's `summary.json` gains
   `external: {name: {status, step, scope, producer, verdict, error}}`, and each key-up row an `external` object with
   the values bound to it by time.
5. **Tests.** The records join the analyser results the tests and the results table read, so `rx_chain.corner_hz`
   works in a threshold expression, a Python test's `NEEDS`, and a table column's `count`. The tool's `checks` and
   `verdict` are votes on the run (source `rx_chain (action, step rxchain)`, kind analyser). **Run-scope threshold
   tests** (`applies: {scope: "run"}`) are evaluated once per revision from the run-level values (`input.*` the owner
   typed with `bind: run`, and the results actions' values); `validate` warns only when such a test reads an analyser,
   which has no run-level value.
6. **Page.** `GET .../revs/{rev}/external` returns the records; the Run section above the list shows an action card
   for each, the run verdict lists the run-level votes, and a key-up's inspector shows the values bound to it. See
   [the card](../../reference/results-file.md#the-card).

## Safety

The path a project names is text from a project, so it gets the same care as every served path: it is resolved inside
the run folder with `inside()` (no `..`, no absolute path elsewhere, no symbolic link, at any step), the file must be a
plain file of at most 2 MB, and it is parsed with a bounded decoder (no `NaN`, no deep nesting) and held to the analyser
limits (short strings, scalar values, 20,000 points a series, 20 series). `files` entries are resolved the same way, may
not be the workbench's own files, and the files route serves only a path the revision named. Nothing here runs a
command: the only command is the action itself, which obeys every rule in [the action rules](README.md#the-rules).

Files are opened without following a link, checked on the open descriptor (a plain file with no other hard link; a pipe
never blocks the analysis) and served from that descriptor. Each named file's size and modification time are recorded
when the revision is made, and the files route answers 410 for a file changed since (a Redo that rewrote a picture), so an
older revision never shows a newer file as its own. The workbench's own file names are listed in `external.RESERVED`; keep
that list in step with the run folder's layout.

A picture a result names opens larger on a click, in the same figure modal as an analyser card's (see
[opening a figure larger](../plugins/cards.md#opening-a-figure-larger)); the modal's **Open original** link goes to the
same checked files route.

## Known gaps

- The files a result names are not copied into the revision: after a Redo rewrites one, the older revision says it
  changed instead of showing the old picture.

- A results action cannot be re-run from its card; Redo the step during the run.
- There is no background action: a results action blocks the timeline until it exits, like any action.
- A free run has no timeline and so no action steps; results actions need a timeline.
- A tool's results are read only when its step exits 0 and the next revision is made; there is no live view of a
  tool's progress beyond its output.
- The comparison report (after the MVP) will read `external/<name>.json` and the vote source the same way.
