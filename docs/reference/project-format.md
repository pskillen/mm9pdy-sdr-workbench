# Project format (schema 1)

A project is a folder with a versioned `project.json`. `sdr-workbench validate <folder>` checks it and lists every
problem with a fix. The whole schema is accepted and run: timelines (with their checks and actions, and an action's
`results` file), tests, decode profiles and analyser options. Unknown keys are errors everywhere.

## Folder layout

```text
my-project/
  project.json                 the manifest (required)
  README.md                    free text for people; never part of the project's hash
  timelines/rxa.json           one file per timeline named in `timelines`
  analysers/measure.py         a custom analyser ...
  analysers/measure.md         ... and its sidecar description (required)
  analysers/measure_test.py    its unit test on synthetic IQ (not a block; `sdr-workbench selftest` runs it)
  tests/seq_increments.py      a python test named in `tests` ...
  tests/seq_increments.md      ... and its sidecar (required)
  decode-profiles/name@2.json  the project's own decode profiles
```

Nothing in the folder is ever imported or run when the project loads. Analyser files are read as text: the loader
takes `VERSION` from the source with `ast` and nothing else.

## `project.json`

| Field | Type | Notes |
| --- | --- | --- |
| `schema` | `1` | Anything else is an error. |
| `id` | slug `^[a-z0-9][a-z0-9-]{0,63}$` | The runs folder name; unique among registered projects. `default` is the built-in project. |
| `name`, `description?` | text | |
| `workbench` | version range, e.g. `">=1.0,<2"` | Tested against the release part of the running version (`0.1.0.dev0` counts as `0.1.0`). Outside the range the project loads **read-only**. |
| `firmware?` | `{name, expects, commit?, note?}` | Shown on the page, copied into every `run.json`; `{firmware}` in a template is `expects`. Recorded, never checked by the workbench. |
| `frequencies[]` | `{id, label, hz, bandwidth_hz}` | At least one; ids unique; 500 kHz to 1.7 GHz. The first is the one runs start on. |
| `dongle?` | `{gain_db, digital_agc?, ppm?, sample_rate?, offset_hz?}` | Overrides the config's dongle defaults for runs under this project. See below. |
| `tags?` | `{name: {values: [...]} or {pattern: "regex"}}` | Names are `^[a-z][a-z0-9_]*$` and must not be a placeholder name. `bandwidth` is reserved: numeric Hz `values` only. |
| `markers?` | `[{key: "1".."9", label, tags?: {name: value}}]` | Keys unique; marker tags must be declared. |
| `decode_profiles?` | `["name@version"]` | Default `["bk4819-2fsk@1"]`. Resolved project, then shared, then built in. |
| `analysers?` | `{name: {mode?, enabled?, options?, timeout_s?, references?}}` | `name` is a built-in (`detector`, `levels`, `spectra`, `audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`, `dpmr`, `ysf`, `lora`, `meshtastic`, `meshcore`, `text5rm`, `textk5`, `dtmf`) or a file in `analysers/`. For FM, AM, SSB, M17, DMR, NXDN, dPMR, YSF, P25, LoRa, Meshtastic MeshCore, 5RM, K5 and DTMF, `mode` selects `off`, `detect` or `expect` (default `detect`, except `text5rm`, `textk5` and `dtmf`, which default to `off` when absent). Other built-ins always run. Legacy `enabled` is ignored for built-ins and produces a warning; `enabled: false` on a mode means Detect, not Off. Custom analysers use `enabled`. `timeout_s` 1 to 600. |
| `tests?` | list | `{id, kind: "threshold", applies?, pass, warn?, why?}` or `{id, kind: "python", file, applies?}`. Expressions are parsed and evaluated: see [expressions](expressions.md) and [python tests](python-tests.md). |
| `results_table?` | `{group_by: [tag...], columns: [...]}` | One table row per combination of the `group_by` tags. Columns: `sent`, `on_air`, `decoded`, `verdict`, or `{id, label, count}` where `count` is an [expression](expressions.md) counting the row's key-ups it holds for (`input.rx == "Good"`; a missing value does not count). Without it the table groups by every tag a key-up carries. See [results table](../features/timelines/results-table.md). |
| `timelines?` | `{id: "timelines/x.json"}` | Paths stay inside the project folder. |
| `actions?` | `{id: {kind, argv, cwd?, env?, timeout_s?, results?}}` | The allow-list; see below. |
| `screens?` | `{id: {label, size, ignore?, regions, rows?, hint?, sample?}}` | Your own [screen presets](screen-presets.md), for `screen-log` input fields. Boxes are `[x, y, w, h]` in screen pixels. |

Detector project options are `analysers.detector.options.hang_s` (0.06–10 seconds, default 0.06; joins gaps shorter than this) and `whole_capture` (boolean, default false). `whole_capture: true` uses every complete 10 ms window in each recorder gap-free segment as a key-up, including quiet windows. Recorder gaps still split key-ups and retain their gap flags. The floor and traces are still measured.

`applies` (on a test): `{tags?: {name: value}, steps?: [step id or glob], markers?: [label], scope?: "keyup" | "run"}`.
`scope: "run"` makes a test judge the run once: a Python test (`SCOPE = "run"`), or a threshold test, which reads the
run-level values: `input.*` typed with `bind: run`, and the values of a [results action](results-file.md)
(`rx_chain.misses == 0`). A run-scope threshold that reads an analyser's value has none to read for the run, so
`validate` warns.

### Dongle block and gain

`gain_db` is a number (0 to 50) or `"auto"`, the tuner's automatic gain. A bare `0` is read as `"auto"` and
`validate` warns: "gain 0 is automatic gain, not 0 dB; the profiling captures clipped 21–27 % of samples this way".
`"auto"` itself gets a softer warning to watch the clipped share. `sample_rate` is 225001 to 300000 or 900001 to
3200000 S/s (default 240000); `ppm` is -200 to 200.

### A custom analyser's settings

`analysers.<name>.options` is free-form and reaches the analyser as `ctx.options`. `timeout_s` (1 to 600, default 60)
bounds the analyser's whole job. `references` is `{name: path}`: project files the analyser reads with
`ctx.reference(name)`, such as a lab table of the vector a radio transmitted. Each path is relative to the project
folder, must stay inside it with no symbolic link on the way, name a plain file and be at most 64 MB;
`validate` reports a bad one. The files are part of the project hash and of each result's stale check. Built-in
analysers take no references. See the [analyser contract](analyser-contract.md).

### Options of built-in analysers

`analysers.fm.options` takes `channel` (`12.5k`, the default, or `25k`: the nominal maximum deviation the peak is
compared with, 2.5 or 5 kHz) and `ctcss_hz` (the CTCSS tone the transmitter should send; a key-up without it gets
`fm.tone_missing`). See [fm](../features/analysis/fm.md).

`analysers.am.options.audio_bw_hz` and `analysers.ssb.options.audio_bw_hz` both take a finite number
from 1800 to 4500 Hz and default to 3000 Hz. This is the upper audio filter edge. For AM the channel extends
that far on either side of the carrier. `analysers.ssb.options.sideband` takes `"auto"` (the default),
`"usb"` or `"lsb"`. For example:

```json
"analysers": {
  "am": {"options": {"audio_bw_hz": 3000}},
  "ssb": {"options": {"sideband": "lsb", "audio_bw_hz": 2700}}
}
```

Set `mode: expect` for AM or SSB to request measurements where automatic detection would step aside; a named
rerun also requests Expect unless the mode is Off. Expect AM can measure a clean idle carrier. Expect SSB can
use a fixed sideband or a lower dominance threshold in `auto`. Signal and length checks still apply.
Unknown or invalid AM and SSB options are validation errors. See [AM](../features/analysis/am.md) and
[SSB](../features/analysis/ssb.md).

If an older project has a custom analyser named `am` or `ssb`, rename its Python file, sidecar and any self-test,
and update its manifest entries and expressions before reanalysing. Stored historical revisions keep their
custom results under the original name.

The generic `fsk4` analyser has no options and keeps its 10 s limit. Detect requires each digital mode's own frame sync. Expect
requests a diagnostic even without sync; available measurements depend on the signal. Off excludes the mode,
including from named reruns. A bare entry and legacy `fsk4.options.protocol` hints use Detect. Multiple modes can
be set to Expect. See [mode migration](../features/analysis/mode-migration.md).

`analysers.levels.options` takes `silent_rms_hz` (the RMS deviation below which a key-up is `silent`, default 10)
and `bandwidth_hz` (the width of the channel the offset centroid is measured in). When `bandwidth_hz` is not given,
the run's frequency `bandwidth_hz` is used (12500 for the default project).

#### Digital key-up duration

Set `max_analysed_s` under `analysers.<mode>.options` for `m17`, `dmr`, `nxdn`, `dpmr`, `ysf` or `p25`. Use a number
from 1 to 120 seconds inclusive. The default is 10 seconds for each mode. The shared key-up loader
caps the input at 120 seconds. Both full and per-key-up analysis use the run's saved project settings.

| Where | Text |
| --- | --- |
| Catalog option | `Maximum key-up duration to analyse, from 1 to 120 seconds.` |
| Catalog result `analysed_s` | `How much of the key-up was analysed, up to the configured limit.` |
| Range error | `max_analysed_s must be a number from 1 to 120 seconds` |
| Range fix | `Give a number from 1 to 120 seconds, or remove the option` |
| Timeout warning | `max_analysed_s is {limit:g} s and timeout_s is {timeout:g} s. This built-in analyser has no per-analyser timeout.` |
| Timeout fix | `Set timeout_s higher than max_analysed_s, or lower max_analysed_s.` |
| Analysis note | `Only the first {self.max_analysed_s:g} s of the key-up was analysed.` |
| Voice note | `The decoded voice covers the first {max_analysed_s:g} s of the key-up.` |

The timeout warning is advisory and appears when the entry's `timeout_s` is at or below the effective
duration limit, including the 10 s default.
The notes appear when the relevant analysis or voice output covers only the beginning of a longer key-up.

### Actions

```json
"send6": {"kind": "action", "cwd": "{project_dir}", "env": ["LAB_SRC"], "timeout_s": 120,
          "argv": ["python3", "-I", "tools/send.py", "--repeat", "6"]}
```

- `kind` is `check` (read-only; exit 0 means OK) or `action`.
- `argv` is a list, never a string, and is never run through a shell. Placeholders (`{run_dir}`, `{run_id}`,
  `{project_dir}`, `{step}`, `{capture}`, `{firmware}`, any declared tag) are filled inside one argument only. `env` holds
  variable **names**, read from the server's environment when the server starts; a value never appears in a project.
- `cwd` (default: the project folder) may use `~` and the same placeholders. `timeout_s` defaults to 60 for a check
  and 600 for an action.
- `results: {name, path}` names a JSON file the action writes; `path` must be under `{run_dir}`. `name` (lower-case
  letters, digits and underscores, starting with a letter, and not an analyser's name) is how tests read the file's
  values (`rx_chain.corner_hz`). When the action exits 0 the file is read, checked and shown as a card; see
  [the results file](results-file.md).
- Checks and actions run as timeline steps; see [actions](../features/actions/README.md).

## Timeline files

```json
{"name": "L3 RX-A", "frequency": "hotspot",
 "recording": {"from": "boot", "to": "back", "stop_after_s": 5, "max_s": 300},
 "steps": [ ... ]}
```

`frequency` is a frequency id. `recording` defaults to `{"from": "start", "to": "end", "stop_after_s": 0,
"max_s": 3600}`; `from` and `to` are `start` / `end` or step ids of this timeline. Every step has `id` (unique in the
file), `block`, `text`, and optionally `hint` and `group` (groups are display only).

The table lists each block's **extra** fields. Every block, `analyse` included, also needs `id`, `block` and `text`
(`validate` refuses a step without a `text`, so `{"id": "an", "block": "analyse"}` is not a step).

| Block | Extra fields |
| --- | --- |
| `prompt` | `expect?: {keyups: n}`; `auto_advance?: bool` (default false; needs `expect` with n of 1 or more); `advance_after_s?` (number 0 to 60, default 2, used only with `auto_advance`; `validate` warns when it is set without it) |
| `timer` | `seconds` (1 to 3600); `auto_start?: bool` (default false: the countdown starts when the step becomes active, a Redo too, with no **Start**); `auto_advance?: bool` (default false: at zero the step finishes `done` and the run moves on, unless the owner pressed **Hold**) |
| `input` | `fields[]: {name, type: choice \| text \| int \| number \| screen-log, options?, screen?, required?}`, `bind: latest-keyup \| pick \| run`. A `choice` field needs `options`; a `screen-log` field needs `screen`. |
| `set-tags` | `tags: {...}` (set them) **or** `choose: {name: [values]}` (ask), `silent?: true`. Values must be declared under `tags`. |
| `check` | `action`: the id of a `kind: check` action |
| `action` | `action`: the id of a `kind: action` action; `confirm?`; `cue_s?` (number >= 0, a target tick on the running clock); `cue_text?` (at most 20 characters, the tick's label, only with `cue_s`) |
| `analyse` | `analysers?: [...]`, `tests?: [...]` (and, as always, `id`, `block` and `text`) |

A `prompt` with `auto_advance` moves on by itself `advance_after_s` seconds after its key-ups: the count is the live
key-ups that started during this attempt (the page's "1 of 2"), and the delay starts when the count reaches exactly
`n`, at the end of that key-up. It never moves on while the radio is keyed (the delay pauses), and more than `n`
key-ups cancel it until the owner presses **Next** or **Redo**. A `timer` with `auto_advance` moves on at zero, or, if the radio is keyed then, as soon as it
is quiet. `validate` warns about a `prompt` with `auto_advance` outside the recording window (before `recording.from`,
after `recording.to`, or on `to` itself with `stop_after_s` 0): no key-up is heard there, so it never moves on.
**Hold** on the step card cancels either for that attempt.

```json
{"id": "send", "block": "prompt", "text": "Key up twice", "expect": {"keyups": 2}, "auto_advance": true,
 "advance_after_s": 1.5}
```

A `text` field takes up to 500 characters. A `screen-log` field holds a radio's log screens and names a
[screen preset](screen-presets.md) in `screen`: a built-in such as `d890-list@1`, or an id under `screens` in
`project.json`. The owner answers it in the screen-log panel on the Bench, from photos of the radio's screen or by
typing (see [screen logs](../features/screen-logs/README.md)). The answer is up to 8000 characters (a D890 dPMR log
is about 830); trailing spaces are trimmed from each line and line endings become `\n`. A test reads it as
`input.<name>` like any typed field.

```json
{"id": "log", "block": "input", "bind": "run", "text": "Type the log from the radio's screen",
 "fields": [{"name": "dpmr_log", "type": "screen-log", "screen": "d890-list@1"}]}
```

The catalogue is fixed: a project cannot add block kinds. `cue_s` and `cue_text` exist on `action` steps only; on any
other block they are unknown keys.

### Placeholders

In `argv`, `cwd`, a step's `text` and `hint`, and an action step's `confirm`: `{run_dir}`, `{run_id}`,
`{project_dir}`, `{step}`, `{capture}`, `{firmware}`, and any declared tag name. `{{` and `}}` write a literal brace.
Anything else in braces is an error.

## What `validate` checks

Each finding is `{where, message, fix}`; an *error* means the project cannot work as written, a *warning* means it
works but probably is not what was meant. Exit status is 0 when there are no errors and 1 otherwise;
`validate --json` prints `{path, ok, errors, warnings}`.

Errors:

- JSON that does not parse, a wrong `schema`, an unknown key, a wrong type or value anywhere in `project.json` or a
  timeline file (every problem in a file is listed at once);
- duplicate ids (frequencies, marker keys, tests, steps, results columns); a frequency outside 500 kHz to 1.7 GHz;
- `sample_rate` outside the dongle's ranges, `ppm` outside -200 to 200, gain outside 0 to 50;
- a tag value that is not declared (in `set-tags`, markers or `applies`), an undeclared tag in `group_by`;
  `bandwidth` with a pattern or non-numeric value; a tag named like a placeholder;
- a timeline `frequency` or `recording.from`/`to` that does not exist; a `check` step pointing at an `action` action
  or the other way round; an unknown action, analyser or test in a step;
- a missing `.md` sidecar for an analyser or python test, a missing python test file, a path outside the folder;
- a threshold expression that does not parse (shown with a caret), or reads an unknown analyser, an undeclared tag or
  an `input` field no timeline asks for; a python test with no `check`, no `VERSION`, a `SCOPE` other than `keyup` or
  `run`, or `NEEDS` naming an analyser the project does not have;
- a decode profile that does not resolve, or a project-local profile that does not parse;
- an unknown placeholder; `argv[0]` that is not an executable file (a `~` or relative path is resolved against
  `cwd`, itself relative to the project folder) or not a bare name on `PATH`; a `cwd` that is not a folder;
  `results.path` not under `{run_dir}`, or a `results.name` a test cannot read or that an analyser already uses; an
  environment name outside `^[A-Z_][A-Z0-9_]*$`;
- an analyser entry that is neither a built-in nor a file, or an unknown `levels` option;
- a screen preset with a box outside its screen or rows that do not fit their region, or a `screen-log` field naming
  a preset that is neither built in nor under `screens` (see [screen presets](screen-presets.md)).

Warnings include frequencies below 24 MHz within the accepted range (“HF below 24 MHz needs a dongle
with a built-in upconverter; other dongles record noise”), gain 0 or `"auto"`, a `workbench` range that excludes the running version (the project opens read-only),
a shell with `-c` as `argv[0]`, an analyser with no `VERSION`, `enabled: false` on a built-in, a test `applies.steps`
glob that matches nothing, `advance_after_s` without `auto_advance`, a key-up prompt with `auto_advance` outside the
recording window.

## What a run keeps

A run under a project writes into `run.json`: `project_snapshot` (the manifest, the timelines, `path`, `builtin`,
`content_hash` and `files`, the SHA-256 of every block file), `firmware` (the manifest's block, or null) and
`project_hash`. Analysis and re-analysis use the saved manifest's detector and built-in analyser options.
Changes to those options apply to new runs. Block files are `project.json`, the
timeline files, `analysers/*.py` and `*.md`, python tests and their sidecars, and `decode-profiles/*.json`; the
`README.md` is not one.

### LoRa options

`analysers.lora.mode` is `off`, `detect` (default), or `expect`. `options.sf` is `auto` or 7–12; `options.bw_hz` is `auto`, 62500, 125000, 250000 or 500000. Auto tries the frequency bandwidth hint first, then 62500, 125000 and 250000 Hz. The sample rate must be at least twice the searched bandwidth.

### Meshtastic and MeshCore options

Set `analysers.meshtastic.mode` and `analysers.meshcore.mode` independently. Detect is the default and
requires the protocol's sync word, a valid LoRa header and CRC, and a packet the analyser can parse.
Expect tries every frame with a valid LoRa header. Off disables the analyser. Both use the search settings
from `analysers.lora.options` even if `analysers.lora.mode` is Off.

For either analyser, set `options.decrypt` to `public` (the default) to try known public channel keys, or
`off` to leave encrypted contents unread. Clear headers and MeshCore adverts are still readable with
decryption Off.

MeshCore also accepts `options.hashtags`, a list of public channel names such as `["#scotland"]`.
These need no secret. With decryption enabled they are tried alongside configured owner keys and
hashtags; a matching packet is labelled `#scotland (hashtag)`.

### TEXT options

`analysers.text5rm.options.rates` and `analysers.textk5.options.rates` are lists of baud rates from 150 to 4800, default `[450, 1200]`. Enabled modes share a scan using the union of their rates. Both modes are off when absent; Analyse as or `--only` can request an absent mode, while an explicit `off` refuses `--only` and allows a per-key-up choice.

`analysers.dtmf` has no options. It is off when absent; set `{"mode": "detect"}` to enable it, or request it with Analyse as or `--only`. An explicit `off` refuses `--only` and permits a per-key-up choice. DTMF uses FM discriminator audio.
