# Actions and checks

**Status:** In progress

A timeline can run its project's own commands. A **check** is a read-only command whose exit code says whether the
bench is ready (0 is OK). An **action** is a command that does something: send a test, pull results over a cable,
run the project's own analysis tool. Both are listed in the project's `actions` map and used by `check` and `action`
steps. The format of the map is in [project-format](../../reference/project-format.md); how to write them is in
[writing a project](../../guide/writing-a-project.md). An action that writes a results file, for a tool that cannot
be an analyser, is described in [results actions](results-actions.md).

> **Receive only.** The workbench itself never transmits. A command a project lists may make other equipment
> transmit (a lab script that keys a radio, say), and the project that lists it is responsible for that.

## The rules

- **The project is the allow-list.** The `actions` map in the run's project snapshot is the only thing that can run.
  The browser sends a step uid (`go`, `stop`, `override`), the server looks the action up. No endpoint takes an argv
  or a command string.
- **No shell of its own.** Every command is started as an argv list with `shell=False`, in its own process group, with
  no stdin, and nothing in the workbench builds a command string. A project that lists `bash -c "..."` is running a shell
  itself: `validate` warns, and the card marks the command line **runs a shell**. A NUL character anywhere in a command is
  refused.
- **The project must validate.** A run does not start if the project folder has `validate` errors; the message names
  the first one. Files under `{project_dir}` are read live when the command runs (the snapshot hashes them but does not
  copy them), so editing a script mid-run changes what the next command does.
- **Templating.** A placeholder is filled inside **one argument only**; it never splits or joins arguments.
  `{run_dir}`, `{run_id}`, `{project_dir}`, `{step}` (the step's id), `{capture}` (the run's `iq.u8`), `{firmware}`
  (the project's pinned build) and the name of any declared tag are known. A tag's value must be one of its declared
  values or match `[A-Za-z0-9._-]{1,64}` without a leading `-` or a `..`, otherwise the step fails with a message naming
  the tag. Put `--` before an argument that is a tag value if the program would take it for an option. `{{` and `}}` are
  literal braces. `cwd` may use `~` and the same placeholders (it defaults to the project folder); `argv[0]` may start
  with `~` or be relative to `cwd`, like a project's own `.venv/bin/python3`, and is resolved without following
  symbolic links so a virtual environment keeps its own site-packages.
- **The resolved argv is shown first.** When the step becomes current its card shows the exact argv, the working
  folder, which secrets it will be given (by name, set or missing) and the timeout, and `run.json` keeps them. With
  `confirm` set on the step nothing runs until **Go**; otherwise it starts at once.
- **Secrets are names.** `env` lists variable names. The server reads their values from its own environment **once,
  when it starts**, and passes the named ones to the command. A missing one disables that step ("needs LAB_SRC in
  the server's environment") with Skip and Abort offered. Output has those values replaced by `***` before it is kept,
  logged or sent anywhere. It also hides the base64 (plain and URL-safe) and hex forms of a value, each line of a
  multi-line value, and a value the command splits across two lines. **The limits:** other encodings (URL-encoding,
  reversed, spaced out, a hash) and a value split across more than two lines are not recognised, and what a command does
  with a secret otherwise (writing it to a file, sending it elsewhere) is the project's responsibility. The command's environment is `PATH`, `HOME`, `LANG`,
  `PYTHONUNBUFFERED=1` (so a Python command's output arrives line by line) and the named variables, nothing else.
- **One at a time.** The action lane runs one command at a time; a second `go` while one runs is refused (409) with
  "Another command is still running". A step that wants to start while the lane is busy waits for **Go**.
- **Nothing outlives its command.** When the command's first process exits, its whole process group is killed, so a
  child that kept the output open cannot hold the lane. If the server itself is killed while a command runs, the next
  start finds it by the recorded process group and command line, stops it (SIGTERM, then SIGKILL) and marks the action
  `interrupted` in `run.json`.
- **Time.** `timeout_s` (default 60 for a check, 600 for an action) ends a command that runs too long: its process
  group gets SIGTERM, then SIGKILL after 5 seconds, and the step is `timeout`.

## What a step does

| Command | Step |
| --- | --- |
| A check exits 0 | `done`, the run moves on. |
| A check exits non-zero, times out or cannot start | Red with its output. **Override** asks why (a reason is required, like the verdict override and Abort) and lets the run go on: the step is `overridden` and the run record keeps the time, the device (Desktop or Phone) and the reason, which the rail and the results' step list show as "check overridden". **Redo** runs it again, **Skip** skips it. |
| An action exits 0 | `done`, the run moves on. |
| An action exits non-zero, times out or is stopped | `failed` (or `timeout`) with the exit code and the last lines. **Redo**, **Skip** and **Abort** are offered. |
| **Stop action…** (while it runs; it asks first) | SIGTERM to its process group, SIGKILL after 5 s. The step is `failed` with "stopped by you". |
| **Abort** the run | The running command is killed the same way and its record says `aborted`. |

While a command runs **Skip** and **Redo** are greyed (the server refuses them too) and **Next** waits for the exit.
A failed attempt stays `failed` in `run.json` when it is redone.

## The card

An action's card shows the clock counting up from the moment the process started, with the optional `cue_s` as a tick
labelled by the step's `cue_text` (else "cue · 5 s") and the hint lit while the cue passes ("press OK on the radio
about 5 s in"). The bar's scale is how long this step took the last time the timeline ran (from earlier `run.json`
files), else 60 seconds, and stretches when the command runs longer. Under the clock: the argv with the parts a
placeholder filled lit, the working folder, the environment names with set or missing, the output (the last 200
lines, mono, following the newest line unless you scroll up) and the exit code. A check shows a spinner, then a tick
or the red result. The rail marks failed, timed-out and overridden steps. The pins line says which check confirmed
the firmware pin (see below). On a phone the running action fills the Steps card, and the dock's primary button is
**Go** before the start and greyed while the command runs.

The firmware pin is checked only by a project's own check step. When a check whose argv uses `{firmware}` has passed
in this run (not overridden), the pins line reads "checked by `<step id>` at 21:10"; until then it says "shown only".

## Output and files

- `job` WebSocket messages `{lane: "action", step, run, lines, from_line, skipped?, exit?, status?}` carry new lines in
  batches every 100 ms; a batch holds at most 200 lines, and a flood says how many it skipped (the page then reads the
  tail). A line longer than 4000 characters is cut. The last message has `exit` (null when the command never started) and `status`.
- `GET /api/runs/current/steps/{uid}/output` returns `{lines, from_line, exit, status}`, the last 200 lines, for a
  page that opened late or missed a batch.
- `<run folder>/actions/<uid>.log` holds the redacted output, for example `actions/send#1.log`. It stops at 20 MB with
  the line "[output truncated: the log stops at 20 MB]".
- The `jobs` state part carries `jobs.action = {step, run, argv, started, running, exit, status}` beside
  `jobs.analysis`.
- Each step instance in `run.json` has an `action` record: `id`, `kind`, `status`, `argv`, `parts`, `cwd`, `env`
  (names with `set`), `timeout_s`, `shell`, `started`, `ended`, `exit`, `log`, `message`, `track_s` and, while it runs,
  `pgid`; a results action also has `results: {name, path}`; a check the owner let pass also has
  `override: {at, device, note}`. See [run-folder](../../reference/run-folder.md).

## Known gaps

- A command that sends for a long time blocks the timeline until it exits. Background and long-running actions, and
  a dry run, come after the first release.
- Environment values are read once when the server starts: a variable set later needs a restart.
- Output is plain text: colour codes are removed, and a command that rewrites a line with carriage returns shows
  each rewrite as part of the line.
- Redaction has the limits written under Secrets above. A held-back line (one that ends like the start of a secret) is
  shown after the next line or a second, whichever comes first.
