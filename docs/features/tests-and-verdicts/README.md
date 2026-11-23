# Tests and verdicts

**Status:** In progress

A project can carry **tests**: checks on what a key-up measured or decoded, and on how key-ups compare with each
other. Every key-up gets a **verdict**, the worst vote any test or analyser cast, with the vote's source and reason
("fail: seq-increments: seq 14, expected 13 (key-up 7)"). The run gets a **computed verdict** from the same rule, and
the owner can **override** it with a note. The verdicts reach the Results list, the Inspector, the runs library and the
export.

| Page | Says |
| --- | --- |
| [Expressions](../../reference/expressions.md) | The one-line language of a threshold test: grammar, what a name can read, examples |
| [Python tests](../../reference/python-tests.md) | `check(keyup, run)`, the attributes, the `run` helpers and their limits |
| [Writing a project](../../guide/writing-a-project.md#tests) | The short path, with the `voice-has-audio` and `seq-increments` examples |

## Two kinds of test

- A **threshold test** is a line in `project.json`: `pass`, an optional `warn`, and a `why`. It is parsed by a small
  recursive-descent parser (`workbench.project.expr`) and evaluated in the analysis worker. There is no `eval`, no
  attribute access and no way to reach Python from an expression.
- A **python test** is `tests/<name>.py` with `check(keyup, run)`. It runs in its own process through the same harness
  as a project's analysers (`workbench.sdk.harness` with a `check` entry): the same scratch directory, scrubbed
  environment, address-space, CPU, file and time limits (30 s), and the same re-check of what it returns. It can look
  at other key-ups through the `run` helper, for example the previous decoded send from the same radio.

A test **applies** to a key-up through `applies` (`tags`, `steps`, `markers`, `scope`); a test that does not apply
casts no vote. Until timelines supply tags, steps and typed input a free run's key-ups have none of them, so a test
that needs them is `unrated` ("needs input.rx; nothing was typed for it") and one limited to a tag does not apply.

## Verdicts and statuses are different things

- A **verdict** is about the radio: `pass < unrated < warn < fail`. `unrated` means "could not judge", and it never
  counts as a pass.
- A **status** (`ok`, `error`, `timeout`) is about the analyser or the test. An `error` is counted, never a verdict:
  a crashed test, an analyser that raised, or a test file that returns something the checks refuse. A threshold test
  that reads a value an errored analyser did not give is `unrated` with the reason ("needs fsk2.crc_ok; fsk2
  errored"), and the analyser's own error is counted in the run's "analyser errors".

## How a verdict is rolled up

- **Key-up:** the worst vote wins (`fail` over `warn` over `unrated` over `pass`), and its source and reason are
  kept. So pass votes plus an `unrated` *test* vote give `unrated` (a test that could not judge never lets a key-up read
  as a pass), while a `warn` or `fail` still wins over `unrated`. An analyser's own `unrated` ("no frame sync")
  is shown but does not outrank a pass; it decides only when nothing else judged. Nothing voted: `unrated`, "no tests apply". A project's
  own analyser that returns a `verdict` votes too, with the analyser as the source.
- **Run (computed):** the worst key-up verdict, or a run-level vote (a run-scope test's, or a results action's own
  checks), by the same order, with its source and the key-up it came from. A run whose key-ups are pass and unrated is
  `unrated`. When the run has votes of its own (a run-scope test's, a tool's checks), a key-up that no test applied to has no
  say, so a project whose tests are all run-scope judges the run from those votes alone; without run-level votes a
  pass key-up and a key-up nothing applied to still give `unrated`. A key-up a redo set aside (superseded) casts no vote and is invisible to the run helpers. If the run was aborted
  (`run.json` `verdict.aborted`) the computed verdict reads `aborted: <reason>`.
- **Run (override):** `POST /api/runs/{project}/{id}/verdict {status, note}` (the note is required) records your own verdict with the time and
  the device label. It is shown as "set by you" beside the computed one, which is never changed, and it survives every
  later analysis. `DELETE` clears it.

A mid-run (provisional) revision evaluates threshold tests only; Python tests run when the recording has stopped
(they would compete with the recorder), and `tests.json` lists them under `skipped`.

## Where the code is

| Path | What |
| --- | --- |
| `src/workbench/project/expr.py` | Tokenizer, parser, `evaluate`, `refs`, `ExprError` (with the caret position), the limits |
| `src/workbench/analysis/tests_eval.py` | `applies`, threshold votes, Python tests through `plugins.run_plugin`, the revision's `tests.json`, the run verdict |
| `src/workbench/analysis/verdicts.py` | `Vote`, `roll_up`, the run verdict view (computed, aborted, override) |
| `src/workbench/sdk/run.py` | The `Run` helper handed to `check` |
| `src/workbench/analysis/worker.py` | Tests after the analysers; `--tests-only` (`retest_run`) |
| `src/workbench/server/analysis_lane.py` | `retest(ref)`: a tests-only job, never replacing a waiting full analysis |
| `src/workbench/server/routes_results.py` | `verdict` (GET, POST, DELETE), `retest`, `revs/{rev}/tests` |
| `src/workbench/store/export.py` | Votes and the run verdict in `results.json`; `verdict` columns in `keyups.csv` |
| `web/views/verdicts.js`, `web/views/run-verdict.js` | The key-up verdict block and the run verdict card |

## What is stored

```
analysis/rev-N/tests.json      {rev, provisional, tests[], skipped[], keyups: {n: {verdict, votes[]}}, run: {computed, votes[], counts, errors}}
analysis/rev-N/summary.json    each key-up row gains "verdict": {status, source, reason} or null
run.json                       "verdict": {computed, override?: {status, note, at, device}, aborted?}
```

A vote is `{source, kind: "test" | "analyser", status, verdict, reason, refs, reads?, why?}`. `refs` are the numbers
of the other key-ups a Python test compared with; `reads` names the analysers a vote rests on, which the Inspector
links to their cards. `run.json` `verdict.computed` is the lane's copy of the newest revision's computed verdict (for
lists); the engine owns `aborted` and the override route owns `override`.

## Re-testing

Tests are cheap, so every analysis revision evaluates all of them. A **tests-only** revision
(`--tests-only`, `POST /api/runs/{project}/{id}/retest`) copies the current revision's analyser results forward
byte for byte, reads the key-ups' tags, steps, inputs and superseded flags again from `run.json` and evaluates the
tests again. The run engine asks for one after a typed input once the run has a revision; the Run verdict card's
**Test again** asks for one after you edit a test.

## Known gaps

- Restoring a superseded key-up re-analyses in full; a tests-only pass would be enough.
- Another browser sees your override only after it reloads or re-opens the run.
- Python test results are not cached across tests-only passes: each pass runs them all again.
- Typed input forms (`input.*`) are bound by the run engine; a free run has none, so tests that read them are
  `unrated`.
- A results action's `checks` and `verdict` vote on the run as analyser votes, with the source
  `rx_chain (action, step rxchain)`; an action that errored is one analyser error, and a test that reads a value of an
  action that did not run is `unrated` with "<name> did not run". See [results actions](../actions/results-actions.md).
- `applies.scope: "run"` makes a test judge the run once. A threshold test reads the run-level values: the run's typed
  input with `bind: run` (`input.halves > 0`) and the values of a results action (`rx_chain.misses == 0`); `tags` has none.
  A run-scope threshold test that reads an analyser has no run-level value to read (analysers have one per key-up),
  so it is `unrated`, and `validate` warns about it. The DM32 example project's four run-scope tests read only input and
  `rx_chain`, so they vote. Dropping `applies.scope` would judge every key-up instead, which is a different test.
- A key-up's vote links scroll to a card only when that analyser has one on the page (the built-ins and the project's
  own do; `detector` has none).
