# Timelines

**Status:** In progress

A project's **timeline** drives a run from the server. Its steps become active one at a time and each waits for the
owner; recording runs in the background over the timeline's recording window; tags set by steps and markers are
carried by every later key-up; typed answers bind to a key-up by time. Any paired browser can press the buttons, and
a second browser or a phone sees the same step because all run state lives in the server.

A **free run** is a run with no steps: press **Free run instead** on the Bench's Ready card (a project with no
timeline shows the free-run form straight away). **Start guided run** starts a **timeline run** of the project's
timeline instead. Its frequency comes from the timeline's
`frequency`, its length ceiling from `recording.max_s`; the dongle settings in the form still apply.

- [Project format](../../reference/project-format.md#timeline-files) defines a timeline file and its blocks.
- [Results table](results-table.md): the bench sheet as a table grouped by tags, with superseded key-ups and `table.csv`.
- [Run folder](../../reference/run-folder.md#timeline-keys-in-runjson) lists the `run.json` keys a timeline run adds.
- [Writing a project](../../guide/writing-a-project.md#writing-a-timeline) shows how to write one.

The built-in **Demo project** (in the project switcher) has a short timeline to try: tag radio A, one voice key-up,
a five second timer, choose a radio, type what Radio B showed, analyse. Recording starts at the voice prompt (`recording.from`), so the first two steps set tags before any sample is kept.

## The steps

| Block | What the owner sees and does |
| --- | --- |
| `prompt` | The text; **Next**. `expect: {keyups: n}` is shown as a hint. |
| `timer` | **Start**, a countdown, then **Next**. With `auto_start: true` the countdown starts as the step becomes active (a Redo starts a fresh one) and there is no **Start**. **Next** is refused until it reaches zero. With `auto_advance: true` the step moves on by itself at zero; **Hold** stops that for this attempt. |
| `input` | A form from `fields` (choice, text, whole number, number; required unless `required: false`) and **Submit**. `bind` says which key-up it belongs to (below). A `screen-log` field also takes photos of the radio's screen: see [screen logs](../screen-logs/README.md). |
| `set-tags` | `tags`: **Next** applies them. `choose`: a button per value (or one pick per tag, then **OK**). `silent: true` with `tags` applies them and moves on without a click. |
| `analyse` | Runs an analysis of what has been captured so far (provisional while recording; the normal one once it has stopped) and moves on. |
| `check`, `action` | Run the project's own command named by `action` (see [actions](../actions/README.md)). A check goes on when it exits 0, else it is red with **Override**; an action shows its argv, an optional **Go** (`confirm`), a running clock with the `cue_s` tick and the output, and goes on when it exits 0. |

Every step also has **Skip**, **Redo** and **Abort** (a running action greys Skip and Redo until it is stopped or exits). `text` and `hint` have their `{placeholders}` filled for display
(`{firmware}`, `{run_id}` and the tags in force; a name with no value stays as written).

## Engine rules

- **State.** The engine (`workbench.run.engine.RunEngine`) holds the run and writes every change to `run.json`
  (atomically). The `run` state part carries it to every browser. After a server restart a run that was active is
  `interrupted` and its active step `aborted`.
- **Steps.** Each step instance has a `uid` (`<step_id>#<attempt>`), `status` (`pending`, `active`, `done`,
  `skipped`, `failed`, `overridden`, `aborted`) and `t_start` / `t_end` on the capture clock (null before recording
  starts) with wall times.
- **Commands name their step.** `POST /api/runs/current/steps/{uid}/{next|skip|redo|start-timer|hold|input|choose}`. A uid
  that is not the active step gets **409** and the page ignores it silently; two browsers pressing **Next** together
  advance once. Input that does not fit gets **400** with a message per field. The `#` in a uid must be sent as
  `%23`.
- **Skip** marks the step `skipped` (a skipped set-tags step sets nothing) and moves on. On an input step that has
  photos of a screen log, Skip and Redo are refused with `fields.discard = "confirm"` until the press carries
  `"discard": true`; the photos stay in the run folder either way.
- **Redo** ends the current attempt (`overridden`; a failed or timed-out command stays `failed` or `timeout`) and starts
  attempt n+1 of the same step. Key-ups that started during
  the old attempt are kept but marked **superseded**: `run.json` `superseded` holds the span, and the final key-up
  gets `superseded: true`. `POST /api/runs/{project}/{id}/keyups/restore {t0}` puts one back (`restored`); results are
  immutable per revision, so a restore queues a tests-only pass (a new revision) and shows from that revision. The page greys superseded key-ups and offers **Restore**: see [results table](results-table.md).
- **Abort** (`POST /api/runs/current/abort {reason}`) needs a reason, sets `verdict.aborted`, stops recording and
  leaves Analyse available. **Stop** in the state band on a timeline run is an abort with the reason "Stopped by the
  owner". A recorder that ends on its own (dongle failure, the length ceiling) aborts the run with its message.
- **Recording window.** `recording: {from, to, stop_after_s, max_s}`. `from` is `start` or a step id: recording
  starts as that step becomes active. `to` is `end` or a step id: recording stops `stop_after_s` seconds after that
  step becomes active (after the last step finishes, for `end`). `max_s` is a ceiling, never the planned length. The
  state part's `recording.window_state` is `before`, `recording` or `after`.
- **Dongle check at Start.** Start opens the dongle before step 1, even when the window starts at a later step, so
  "Dongle busy" appears before any radio work and a Start that fails leaves no run folder. The recorder is started
  *armed* (`--armed`): it reads the device but discards samples until the engine sends it `SIGUSR1`, when the
  window's `from` step opens; counters and the capture clock start there. `SIGTERM` still stops it.
- **Tags.** `set-tags` steps and markers that carry `tags` change the tags in force. A key-up takes the tags in force
  when it **started** (a set-tags step pressed while it was still going does not change it), the step that was
  active then, and the nearest marker before it. A change made before recording starts counts from the start of the
  capture. The `bandwidth` tag sets the channel width the key-up is measured in.
- **Input binding stores a time**, not a number: the midpoint of the latest live key-up (`latest-keyup`), of the one
  the owner picked (`pick`), or no time (`run`). A `latest-keyup` input may also carry `keyup_t`, the midpoint of
  another key-up the owner picked with "Change key-up…"; it is used instead of the latest one, and a `keyup_t` that is
  present but not a non-negative number gets **400**. After analysis the final key-up that covers that time takes the
  values as its `input`, whatever number live gave it.
- **Auto-advance.** Nothing moves on by itself unless the timeline says so with `auto_advance`. The engine's 0.1 s
  tick finishes such a step `done` and moves on: a timer when its countdown reaches zero. **Hold**
  (`POST .../{uid}/hold`) cancels that for the attempt: the step instance gets `advance_held: "owner"` and waits for
  **Next** as any other step. Hold on a step without `auto_advance`, or one already held, gets **409**. **Redo** starts
  a fresh attempt, armed again. **Next**, **Skip** and **Abort** work as before.
- **Refusals.** A press for a step that is no longer active gets **409** with `stale: true`; the page ignores it. Any
  other 409 (such as "Wait for the timer to finish") carries its message and the page shows it.
- **The clock.** The run state carries `now`, the server's wall clock; the page keeps the difference to its own clock
  and counts timers against `timer_end` with it, so a phone with a wrong clock still agrees with the server.

## The state part

`run` is `null` with no timeline run, else:

```json
{"run": {"project": "demo", "id": "20261122-193456-demo"},
 "timeline": {"id": "demo", "name": "Demo: ..."},
 "state": "running",
 "ended": null,
 "total": 7, "index": 2,
 "current": {"uid": "keyup#1", "step_id": "keyup", "block": "prompt", "text": "Key up on voice", "hint": "...",
             "group": "Voice", "attempt": 1, "status": "active", "timer_end": null,
             "auto_advance": false, "advance_held": null, "fields": null,
             "choose": null, "expect": {"keyups": 1}, "cue_s": null},
 "up_next": [{"step_id": "wait", "block": "timer", "text": "...", "group": "Voice"}],
 "tags": {"radio": "A", "kind": "voice"},
 "recording": {"window_state": "recording", "stop_at": null},
 "now": 1795000000.4}
```

`state` is `running`, `finishing` (every step done, recording still running for `stop_after_s`) or `ended`; then
`ended` is `{kind: completed | aborted | interrupted, reason?}` and `current` is null. `index` counts from zero.
`timer_end` is server wall time in seconds. `auto_advance` says the step moves on by itself; `advance_held` is null,
or `owner` after **Hold**. The state stays until the next run starts.

`GET /api/runs/current/steps` returns the steps, `tags_timeline`, `inputs`, `superseded` and `restored` of the
current run; `{run: null, steps: []}` for a free run.

## The page

The Bench shows the **run column** while a timeline runs: a tags bar, the step card, up next and the step rail, with
the Live column beside it, and on a phone a dock with Stop and the primary button. After the run the card shows the
outcome and, for a run with samples, **Analyse**. The state band's **Stop** still works. What each part shows, the
keyboard and the above-the-fold rule are in [bench.md](bench.md).

## Known gaps

- `analyse` ignores its `analysers` and `tests`. An action's `results` file is not read yet.
- The page has no countdown to the recording window.
- The state band reads **STARTING** while an armed recorder waits for its window to open.
- `bandwidth` reaches plug-in analysers as the run's first tagged key-up's value; each key-up's own tags are exact.
- Repeat and loops, parameter tables and dry-run come after the first release: unroll a loop and use `group`.
