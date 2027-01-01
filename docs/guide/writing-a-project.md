# Writing a project

A project is a folder you hand to the workbench: it says what to listen to, what to measure and, later, which
steps to walk through. This page is for whoever writes one, a person or an agent. The full schema is in the
[project format reference](../reference/project-format.md).

## The smallest project

```text
my-bench/
  project.json
```

```json
{
  "schema": 1,
  "id": "my-bench",
  "name": "My bench",
  "workbench": ">=1.0,<2",
  "frequencies": [{"id": "main", "label": "Main channel", "hz": 433400000, "bandwidth_hz": 12500}]
}
```

That is enough to run free recordings on 433.4 MHz under `my-bench`. Add what you need as you go; every field beyond
these four is optional.

## Check it, then register it

```bash
sdr-workbench validate ~/work/my-bench
sdr-workbench projects add ~/work/my-bench
```

`validate` prints every problem at once, each with where it is, what is wrong and how to fix it. Errors make it exit
with status 1; warnings are printed and it still exits 0. `validate --json` gives the same as data. Run it after every
edit. Then pick the project in the header's project chip (or the device menu on a phone) and start a run.

## Folder layout

| Path | What it is |
| --- | --- |
| `project.json` | The manifest. Required. |
| `README.md` | What this project is for, in plain words, for the next person. |
| `timelines/*.json` | Step lists, named in `timelines`. |
| `analysers/name.py` and `name.md` | Your own measurement code and a description of what it returns. The `.md` is required; a `name_test.py` with a test on synthetic IQ is run by `sdr-workbench selftest`. See [writing an analyser](writing-an-analyser.md). |
| `tests/name.py` and `name.md` | Python pass/fail checks named in `tests`, each with a sidecar. |
| `screens` in `project.json` | Your own [screen presets](../reference/screen-presets.md): the layout of a radio's log screen, for a `screen-log` input field. The built-in `d890-list@1` needs no entry. |
| `decode-profiles/name@2.json` | Your own decode profiles (see the [decode profile reference](../reference/decode-profile.md)). |

## Rules worth remembering

- **Use names, not values, for secrets.** An action lists the environment variable names it needs, such as
  `"env": ["LAB_SRC"]`; the workbench reads the values from the environment it was started in. A token or password
  must never be written into a project file.
- **Commands are argv lists.** `"argv": ["python3", "tools/send.py", "--repeat", "6"]`, never one string and never
  through a shell (`bash -c` is warned about). Give the working directory as `cwd`; `{project_dir}` is the project
  folder and `{run_dir}` the run's own folder.
- **A timeline runs your commands as `check` and `action` steps.** See [Checks and actions](#checks-and-actions).
- **Tools with their own Python run as actions.** Code that needs its own virtual environment or imports from another
  repository cannot be an analyser, because analysers run with the workbench's Python. Run it as an action with that
  environment's interpreter as `argv[0]`, and let it write a results file under `{run_dir}`.
- **Declare tags before using them.** A tag's values are listed once under `tags`; every marker, step and test that
  names a value is checked against that list. `bandwidth` is reserved and takes numbers in hertz only.
- **Gain `0` means automatic gain**, not 0 dB. Write `"auto"`, or a manual gain above 0. A project's `gain_db` is a
  starting point: set the gain on the Live **Clip 1 s** readout, and keep it under 1 %.
- **Pin the firmware** you test with `firmware: {name, expects}`. The page shows it and every run records it. It is
  not checked unless the project has a step that checks it.
- **A run snapshots the project** when it starts. Edit the folder while recording and nothing changes for that run;
  the page says "changed on disk" and the next run uses the edit.

## Checks and actions

List a command once under `actions`, then use it from a step. A **check** reads something and exits 0 when it is
fine; an **action** does something and may run for a while. The step names the action by id.

```json
"actions": {
  "layout-matches": {"kind": "check", "timeout_s": 2,
                     "argv": ["grep", "-q", "{firmware}", "{project_dir}/files/lab_layout.json"]},
  "send6": {"kind": "action", "cwd": "~/git/radios/dm32-lab", "env": ["LAB_SRC"], "timeout_s": 120,
            "argv": ["python3", "-I", "tools/lab/bench/m17_bench_refl.py", "send", "--repeat", "6"]},
  "pull": {"kind": "action", "cwd": "{project_dir}",
           "argv": ["python3", "tools/lab_pull.py", "--out", "{run_dir}/pull/{variant}"]}
}
```

```json
{"id": "layout", "block": "check", "action": "layout-matches", "text": "Lab layout file is for build {firmware}"},
{"id": "send", "block": "action", "action": "send6", "text": "Send 6 overs (about 40 s)",
 "hint": "While this runs: press OK on the radio about 5 s after it starts", "cue_s": 5, "cue_text": "press OK"}
```

- **Use `cue_s` for timed presses.** The card's clock counts up and puts a tick at `cue_s`, labelled by `cue_text`
  (20 characters at most, else "cue · 5 s"); the step's `hint` lights up as the tick passes. Put the recording window
  around the send (`recording.from` the step before, `to` the step after) so the capture covers it.
- **Add `confirm`** (a question such as "Is the radio in Lab mode?") to make the card wait for **Go** before the command
  starts. Without it the command starts as soon as the step opens.
- **Placeholders** are `{run_dir}`, `{run_id}`, `{project_dir}`, `{step}`, `{capture}` (the run's `iq.u8`),
  `{firmware}` and your tag names. A placeholder fills inside one argument and never splits it; a tag value with a
  space or a `;`, a leading `-` or a `..` in it is refused unless you declared it. Put `--` before an argument that is
  a tag value if the program could take it for an option.
- **A check that uses `{firmware}`** is how the pins line learns the firmware was checked: when it passes, the line says
  "checked by `<step id>`". A passing check that does not use `{firmware}` does not confirm the pin.
- **Secrets by name.** `"env": ["LAB_SRC"]` hands the command the variable `LAB_SRC` from the environment the workbench
  was started in. If it is not set the step says "needs LAB_SRC in the server's environment" and offers Skip or Abort.
  Its value is hidden (`***`) in the output, in its plain, base64 and hex forms; other encodings are not, so do not have
  the command print the secret.
- **A run starts only if the project validates.** `validate` errors stop it; the warning for `bash -c` does not, but the
  card marks that command **runs a shell**.
- **One command at a time**, no shell of the workbench's own, killed after `timeout_s` (60 s for a check, 600 s for an action). A running
  action blocks the timeline until it exits, or until the owner presses **Stop action**.
- **A tool with its own Python: write a results file.** See the next section.
- **Remember receive only.** A command you list may make other equipment transmit. The workbench does not check what it
  does; you are responsible for it.

### A tool with its own Python: write a results file

A tool that needs its own interpreter, working folder or flags (the DM32 `rx_chain`, which needs the lab's own virtual
environment) cannot be an analyser. Run it as an action that writes a **results file**, and the workbench shows it as a
card, lets your tests read its values and counts its own checks in the verdict.

```json
"rx-chain": {
  "kind": "action", "cwd": "{project_dir}", "timeout_s": 300,
  "argv": ["python3", "-E", "-s", "tools/lab/bench/rx_chain.py", "--pull", "{run_dir}/pull/{variant}",
           "--sdr", "{capture}", "--out-dir", "{run_dir}/rx_chain/{variant}",
           "--workbench-results", "{run_dir}/results/rx_chain.json"],
  "results": {"name": "rx_chain", "path": "{run_dir}/results/rx_chain.json"}
}
```

```json
{"id": "no-misses", "kind": "threshold", "applies": {"scope": "run"}, "pass": "rx_chain.misses == 0"},
{"id": "hp-corner", "kind": "threshold", "applies": {"scope": "run"},
 "pass": "rx_chain.corner_hz <= 300 and rx_chain.order == 1"}
```

- **The tool writes the file; the project only says where.** The format is in [the results file](../reference/results-file.md)
  (values, series, `checks`, a `verdict`, `keyups` bound by time, `files` under the run folder). A wrapper turns the
  tool's own output (for DM32, `rx_chain.json` and the pull's `rxa.json`) into that file and states its own fail rules as
  `checks`: each is a vote on the run.
- **Check the file before the owner sees it:** `sdr-workbench validate --results path/to/rx_chain.json` prints each
  problem with its JSON path.
- **Tests read `<name>.<value>`.** A `scope: "run"` threshold test judges the run once from the file's values and the run's
  typed input (`input.halves > 0`); a test without it judges every key-up and reads the same values.
- **If the tool fails** (a non-zero exit, no file, a file that does not match) the card says why with the command's last
  lines, and tests that read it are not rated. Redo the step to run it again.

## How it looks in the workbench

Register the folder and open the **Project** tab: that page is what the owner sees of your work, so write for it.

- **Overview** shows your `description`, the validation report (each problem with its fix) and your `README.md`.
  Markdown is rendered safely: raw HTML shows as text, only `http`, `https` and `mailto` links work, and images show
  as their alt text. Keep the README short and plain.
- **Analysers** and **Tests** show each custom block's version, options and its `.md` sidecar, so the sidecar is the
  documentation people read there. A python test or analyser with no `.md` shows a prompt to write one.
- **Timelines** shows each step with its block icon, text and hint, and groups collapsed. Hints are the second line
  of each step, so write them for someone at the bench.
- **Actions** shows each argv as chips with `{placeholders}` highlighted, and each `env` name as set or missing in
  the server's environment. Never put a secret in `argv`: list its name under `env` and set it where the workbench starts.
- The **pins line** at the top of the Bench page (the end of the Steps tab on a phone) says whether the project was made for this workbench version (green) or
  not (amber: the project opens read-only, with the reason) and shows the firmware you pinned: "shown only", or
  "checked by `<step id>`" once a check step that uses `{firmware}` has passed in the run.

## Writing a timeline

A timeline file is a list of steps the owner walks through at the bench. The workbench shows one step at a time
and waits for the owner: nothing moves on by itself unless a timer or key-up prompt says `auto_advance`, so write each
step as one thing to do.

```json
{"name": "Bench 1", "frequency": "main",
 "recording": {"from": "start", "to": "end", "max_s": 600},
 "steps": [
   {"id": "ra", "block": "set-tags", "text": "Radio A transmits", "tags": {"radio": "A"}},
   {"id": "kv", "block": "set-tags", "text": "Voice rows", "silent": true, "tags": {"kind": "voice"}},
   {"id": "v1", "block": "prompt", "group": "Voice", "text": "Key up on voice", "expect": {"keyups": 1}},
   {"id": "w", "block": "timer", "seconds": 5, "text": "Let the receiver settle"},
   {"id": "rx", "block": "input", "bind": "latest-keyup", "text": "What did Radio B show?",
    "fields": [{"name": "rx", "type": "choice", "options": ["Good", "Bad", "Drop"]}]},
   {"id": "an", "block": "analyse", "text": "Analyse the run"}
 ]}
```

- **Pick the block that matches the job.** `prompt` asks for an action and waits for **Next**; `timer` is a prompt
  with a countdown (`"auto_start": true` starts it as the step opens, with no **Start**, and `"auto_advance": true` moves on at
  zero, or as soon as the radio stops transmitting if it is keyed then, so `{"seconds": 5, "auto_start": true, "auto_advance": true}` is a hands-free five second wait);
  a `prompt` with `"expect": {"keyups": 2}` and `"auto_advance": true` moves on `advance_after_s` (default 2)
  seconds after the second key-up, never while the radio is keyed, and stops for the owner if it hears a third; `set-tags` sets tags (`silent` for a bookkeeping step, `choose` to ask);
  `input` collects typed values; `analyse` analyses what has been captured so far. `check` and `action` are not run
  yet, and a timeline that uses them will not start.
- **Ask for a radio's log with `screen-log`.** An `input` field of type `screen-log` with `"screen": "d890-list@1"`
  names the layout of the radio's log screen (a built-in preset, or one under `screens`). On the Bench the owner gets
  a panel: **Add photo…** (a JPEG or PNG), an aligner to put the radio's LCD in the preset's outline, the rows the
  reader found to correct, and **Submit**. With no reader set up the owner types the log as plain text. The answer is
  one string, a line per row with its number first (`3 > 20 30`), and a Python test reads it as
  `run.input["log"]` (for a `bind: run` step) or `keyup.input["log"]` (for a step bound to a key-up), in a
  [Python test](../reference/python-tests.md):

  ```json
  {"id": "copy-log", "block": "input", "bind": "run", "text": "Copy the dPMR log from the radio's screen",
   "fields": [{"name": "log", "type": "screen-log", "screen": "d890-list@1"}]}
  ```

  ```python
  from workbench.sdk import verdict

  VERSION = "1.0.0"
  SCOPE = "run"


  def check(keyup, run):
      rows = dict(line.split(" ", 1) for line in run.input["log"].splitlines())
      if rows.get("2", "").startswith("rx"):
          return verdict("pass", "the radio logged the receive")
      return verdict("fail", "row 2 of the radio's log is not a receive")
  ```

  The built-in Demo project's "copy a radio's log from its screen" timeline is a working example. See
  [screen logs](../features/screen-logs/README.md).
- **Tags describe the key-ups that follow.** A key-up carries the tags in force when it started, so put the
  `set-tags` step before the step that makes the transmission. Markers with `tags` set tags too, from the moment
  they are pressed. Declare every value under `tags` in `project.json`. The `bandwidth` tag changes the channel
  width the key-up is measured in.
- **Bind an input to the right key-up.** `latest-keyup` takes the latest key-up heard when the form is sent (so
  place the input right after the step that keys up; the owner can still pick another key-up with "Change
  key-up…" on the card); `pick` lets the owner choose from the key-ups heard; `run`
  belongs to the whole run (a results screen, a counter).
- **Set the recording window.** By default recording runs from Start to the end of the last step. Name a step in
  `from` to start later (the dongle is still opened at Start, so a busy dongle shows up before any radio work) and a
  step in `to` with `stop_after_s` to stop a few seconds after it opens. `max_s` is a ceiling, not the planned length.
- **Use `group` for sections** and `hint` for the second line. Groups only label and collapse steps; they do not
  loop. Loops, repeat counts and parameter tables come after the first release: for now unroll them, one step per
  repeat, and give each repeat the same `group`.
- **`text` and `hint` take placeholders** (`{firmware}`, `{run_id}`, and any declared tag name), filled for display
  only. Write `{{` and `}}` for literal braces.
- The owner can **Skip** a step, **Redo** it (key-ups from the redone attempt are kept but set aside until restored)
  or **Abort** the run with a reason. Design steps so any of those is safe.

The built-in **Demo project** is a small working example.

## The results table

A `results_table` in `project.json` makes the bench sheet: one row per combination of the tags you group by, with how
many sends there were, how many were heard and decoded, what the owner typed, and the worst verdict.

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

`sent` comes from the `expect` of your `prompt` steps, so give each send step `"expect": {"keyups": 1}`; a count
column counts the key-ups of the row for which its expression holds, over `tags`, `input` (what an `input` step
typed) and analyser values. Set the row's tags in a `set-tags` step before its sends, and answer each send with an
`input` step bound to `latest-keyup`. The Results region then opens on a **By tag** table, and **table.csv** in the
run's `export/` holds the same rows. Details: [results table](../features/timelines/results-table.md).

For a tagged AM or SSB bench run, count only key-ups with a matching measurement. These columns count
AM key-ups without detected over-modulation and key-ups measured as USB. Skipped fragments and missing
readings contribute zero to the matching count.

```json
"results_table": {
  "group_by": ["kind"],
  "columns": [
    {"id": "am_clean", "label": "Clean AM", "count": "am.over_modulation == false"},
    {"id": "usb", "label": "USB", "count": "ssb.sideband == \"usb\""}
  ]
}
```

## Tests

A project's `tests` say what a good key-up looks like. Every key-up gets a verdict (`pass`, `warn`, `fail`, or
`unrated` when nothing could judge it) from the worst test that applied, with the test's name and reason beside it. A test that could not judge makes
the key-up `unrated`, unless another test warns or fails. The run gets a verdict too, which you can override with a note. See
[tests and verdicts](../features/tests-and-verdicts/README.md).

A **threshold test** is one line, in a tiny expression language (no code runs):

```json
{"id": "voice-has-audio", "kind": "threshold", "applies": {"tags": {"kind": "voice"}},
 "pass": "levels.rms_dev_audio_hz >= 20 and levels.peak_dev_hz >= 100",
 "warn": "levels.rms_dev_audio_hz >= 10",
 "why": "Under 10 Hz RMS in 300 Hz–3 kHz is a dead carrier (fail); under 20 Hz is a quiet voice (warn)"}
```

If `pass` holds, the key-up passes; else if `warn` holds it warns; else it fails. A value that is not there makes the
test `unrated` with the reason, never a fail. Names read an analyser's values (`levels.rms_dev_audio_hz`,
`fsk2.fields.seq`), the tags (`tags.rate`) or typed answers (`input.rx`). See [expressions](../reference/expressions.md).

See [DMR and M17 migration](../features/analysis/mode-migration.md) to update tests and tables that used the combined `fsk4` result.

**Grading M17 voice.** `m17` reports how loud and how bassy the decoded voice is, and what the Codec 2 frames
say about the encoder's input (see [M17 decoded voice](../features/analysis/m17.md#decoded-voice)). These tests use **warn lines
only**: they pass a healthy voice and warn on anything else that decoded, and never fail, because a quiet or bassy
voice is something to look at, not a verdict. The `warn` line `m17.voice_decoded == true` is true for every
key-up whose voice was decoded, so a key-up that misses the `pass` line gets a warn with the readings shown. With no
M17 voice (or no Codec 2 library) the values are absent and the test is `unrated`.

```json
{"id": "m17-voice-level", "kind": "threshold", "applies": {"tags": {"kind": "voice"}},
 "pass": "m17.voice_silent == false and m17.voice_rms_dbfs >= -30 and m17.voice_low_share <= 0.5",
 "warn": "m17.voice_decoded == true",
 "why": "Decoded M17 speech about -20 dBFS and 15 % under 300 Hz is healthy; quieter than -30 dBFS or over 50 % bass is worth a look (mic gain, DC offset, rumble)"},
{"id": "m17-encoder-input", "kind": "threshold", "applies": {"tags": {"kind": "voice"}},
 "pass": "m17.c2_energy_median >= 14 and m17.c2_lsp1_min_share <= 0.8",
 "warn": "m17.voice_decoded == true",
 "why": "Codec 2 energy median under 14 means the encoder got a quiet signal; the first LSP at its minimum in most frames is a DC offset on the encoder input"}
```

A muted microphone makes the first test warn (never fail). At Codec 2 1600 the second test is `unrated`, because
those two values are empty there.

<a id="grading-fm"></a>**Grading FM voice.** An analog FM voice key-up has `fm` values (see
[fm](../features/analysis/fm.md)); a digital key-up, a dead carrier and noise have none, so each test's `warn` line
keeps them out of the verdict. Set the channel width and the tone you expect under `analysers.fm.options`
(`{"channel": "12.5k", "ctcss_hz": 88.5}`).

| Check | Expression |
| --- | --- |
| Deviation inside the channel | `fm.over_deviation == false` |
| The right CTCSS tone | `fm.tone_missing == false`, or `fm.ctcss_hz == 88.5` |
| A DCS code | `fm.dcs_code == "023"` |
| Tone deviation | `fm.ctcss_dev_hz >= 200 and fm.ctcss_dev_hz <= 400` |
| On frequency | `abs(fm.carrier_offset_hz) <= 500` |
| Clean audio | `fm.audio_snr_db >= 30` and `fm.hum_share <= 0.1` |

### Grading AM and SSB

On a controlled AM tone step, check for over-modulation. On a USB speech step, leave SSB on `auto` to test
the measured RF polarity. Declare the `kind` tag, set its value before each step, and add these objects to
the project's `tests` array.

```json
[
  {"id": "am-depth", "kind": "threshold", "applies": {"tags": {"kind": "am-tone"}},
   "pass": "am.over_modulation == false"},
  {"id": "ssb-polarity", "kind": "threshold", "applies": {"tags": {"kind": "usb-speech"}},
   "pass": "ssb.sideband == \"usb\""}
]
```

A skipped mode, an idle AM carrier without a depth reading, or a floor-limited SSB leakage reading leaves a
test that needs the missing value unrated. For a controlled bench stimulus you can also check a carrier
offset, for example `abs(am.carrier_offset_hz) <= 100`, or a measurable suppression ratio such as
`ssb.opposite_sideband_suppression_db >= 25`. Set those limits for the stimulus and receive chain you use.
See [AM](../features/analysis/am.md), [SSB](../features/analysis/ssb.md) and the
[project options](../reference/project-format.md#options-of-built-in-analysers).

<a id="grading-p25"></a>**Grading P25.** A P25 key-up has `p25` values (see [p25](../features/analysis/p25.md)); any
other key-up has none, so each test's `warn` line keeps it out of the verdict.

| Check | Expression |
| --- | --- |
| The right NAC | `p25.p25_nac == 659` (0x293) |
| Deviation within 10 % | `abs(p25.outer_vs_nominal_pct) <= 10` |
| No frames lost | `p25.p25_frame_share >= 0.95` |
| Clean link | `p25.ber_est <= 0.01` |
| The right talkgroup and radio | `p25.p25_tgid == 1001 and p25.p25_src == 1234567` |
| In the clear | `p25.p25_encrypted == false` |

<a id="grading-nxdn"></a>**Grading NXDN.** An NXDN key-up has `nxdn` values (see [nxdn](../features/analysis/nxdn.md));
any other key-up has none, so each test's `warn` line keeps it out of the verdict.

| Check | Expression |
| --- | --- |
| The right rate and RAN | `nxdn.nxdn_rate == 48 and nxdn.nxdn_ran == 1` |
| Deviation within 10 % | `abs(nxdn.outer_vs_nominal_pct) <= 10` |
| No frames lost | `nxdn.nxdn_frame_share >= 0.95` |
| Clean link | `nxdn.ber_est <= 0.01` |
| The right group and radio | `nxdn.nxdn_dst == 100 and nxdn.nxdn_src == 1234` |
| In the clear | `nxdn.nxdn_cipher == "none"` |

**Grading YSF.** For a confirmed [Fusion](../features/analysis/ysf.md) signal, check the digital group with
`ysf.ysf_dg_id == 23`. To assess reception, check both `ysf.ysf_frame_share >= 0.95` and `ysf.ber_est <= 0.01`.
The share measures only the span between checked frames.

<a id="grading-dpmr"></a>**Grading dPMR.** A dPMR key-up has `dpmr` values (see [dpmr](../features/analysis/dpmr.md));
any other key-up has none, so each test's `warn` line keeps it out of the verdict.

| Check | Expression |
| --- | --- |
| The right colour code | `dpmr.dpmr_colour_number == 1` |
| Deviation within 10 % | `abs(dpmr.outer_vs_nominal_pct) <= 10` |
| No frames lost | `dpmr.dpmr_frame_share >= 0.95 and dpmr.dpmr_start_known == true and dpmr.dpmr_end_known == true` |
| Clean link | `dpmr.ber_est <= 0.01` |
| The right IDs | `dpmr.dpmr_called_id == "0x01FFFF" and dpmr.dpmr_own_id == "0x01FFFF"` |
| A standard pulse | `dpmr.dpmr_shaping == "spec"` |
| Readable by a standard receiver | `dpmr.dpmr_standard_read == true` |

`dpmr_frame_share` counts frames lost at the start or end of a call only when the header (`dpmr_start_known`) or the
end frame (`dpmr_end_known`) was read, since they fix where the call starts and stops. Without them the share alone
cannot say that nothing was lost, so the check asks for both. A call longer than the analysed length (10 s by
default) never has its end frame read, so this check fails it however clean it is: set
`analysers.dpmr.options.max_analysed_s` (up to 120) above your longest call, or drop the `dpmr_end_known` part and
accept that losses at the end are not counted.

<a id="grading-dmr"></a>**Grading DMR.** A DMR key-up has `dmr.dmr_*` signalling values (see [DMR analysis](../features/analysis/dmr.md))
and the eye and BER values read DMR's own way: `dmr.eye_open` is the RRC α 0.2 view over the bursts only, and
`dmr.ber_est` counts the corrections in the SYNC, slot type, BPTC payload, EMB and embedded LC (not the voice bits) and
is empty without bursts, which leaves the test `unrated`. The ones a bench test usually wants:

| Want | Expression |
| --- | --- |
| A DMR signal at all | `dmr.dmr_sync_found == true` |
| Colour code | `dmr.dmr_colour_code == 1` |
| Caller and talkgroup | `dmr.dmr_src == 2357910` and `dmr.dmr_dst == 9` |
| Link control read from a header or terminator | `dmr.dmr_lc_ok == true` |
| Bursts not lost | `dmr.dmr_burst_share >= 0.95` (the value is a ratio because expressions have no arithmetic) |
| Symbol clock | `dmr.symbol_rate_hz >= 4795 and dmr.symbol_rate_hz <= 4805` |
| Deviation within ETSI's 10 % | `abs(dmr.outer_vs_nominal_pct) <= 10` |
| Eye open, BER | `dmr.eye_open >= 0.5` (warn at 0.3), `dmr.ber_est <= 0.01` (warn at 0.05) |

```json
{"id": "dmr-sync", "kind": "threshold", "pass": "dmr.dmr_sync_found == true",
 "why": "No DMR sync: the radio is not sending DMR, or the signal is too poor to read"},
{"id": "low-ber", "kind": "threshold", "pass": "dmr.ber_est <= 0.01", "warn": "dmr.ber_est <= 0.05",
 "why": "Bits corrected in the sync, slot type, LC and EMB (not the voice); a clean bench link corrects almost nothing"},
{"id": "bursts", "kind": "threshold", "pass": "dmr.dmr_burst_share >= 0.95", "warn": "dmr.dmr_burst_share >= 0.8",
 "why": "Bursts the decoder could not read are lost speech at the receiver"}
```

On a key-up with no DMR the `dmr_*` values other than `dmr_sync_found` are absent, so those tests are `unrated`, not
failed. `dmr_sync_found` itself is written when `protocol` is `auto` or `dmr` (false on a key-up with no SYNC, so
`dmr_sync_found == true` fails there); under `protocol: m17` it is absent and that test is `unrated`. On a closed eye
`outer_vs_nominal_pct` is absent too, so the deviation test is `unrated`. The DMR card and the results list read the same values: the call, colour code and BER you test are the ones on
screen.

A **python test** is for a check that needs another key-up: `tests/<name>.py` with a sidecar `.md`, and a `check`
function that gets the key-up and a `run` helper.

```python
from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["fsk2"]


def check(keyup, run):
    prev = run.previous(keyup, tags={"radio": keyup.tags["radio"], "kind": "data"}, decoded="fsk2")
    if prev is None:
        return verdict("unrated", "first decoded send from this radio")
    want = prev.values["fsk2"]["fields"]["seq"] + 1
    got = keyup.values["fsk2"]["fields"]["seq"]
    if got == want:
        return verdict("pass", f"seq {got} = {want - 1} + 1", refs=[prev.n])
    if got < want - 1:
        if run.between(prev, keyup, marker="Power cycled"):
            return verdict("pass", f"seq restarted at {got} after a power cycle", refs=[prev.n])
        return verdict("warn", f"seq went back to {got} from {want - 1}: power cycle not marked?", refs=[prev.n])
    return verdict("fail", f"seq {got}, expected {want}", refs=[prev.n])
```

See [python tests](../reference/python-tests.md). `applies` limits a test to key-ups with certain tags, steps or
markers; a test that does not apply casts no vote. A free run has no tags, so a test limited to `kind: voice` applies
only on a timeline run that sets that tag.

## What runs today

Free runs under the project (its frequency, dongle settings and markers), its decode profiles in the analysis of
every run, and the options for the built-in `levels` analyser. Your own analysers run on every key-up. Timelines of
prompts, timers, inputs, set-tags and analyse steps run, and the Bench offers each one as the guided run (see [timelines](../features/timelines/README.md));
`check` and `action` steps are read and validated but do not run yet, so a project can be written ahead of them.
Project tests run after every analysis, and the Results list, the Inspector, the Runs list and the export show their
verdicts.

## Choose which modes to measure

Before changing an existing project, back up its `project.yaml`. Under `analysers`, set each of FM, AM, SSB,
M17, DMR, NXDN, dPMR, P25 and LoRa to `mode: off`, `mode: detect` or `mode: expect`. For example:

```yaml
analysers:
  fm:
    mode: detect
  nxdn:
    mode: expect
  p25:
    mode: off
```

Detect is the default: digital modes need their own frame sync. Expect asks for a diagnostic even without sync;
the result is marked **no frame sync**, and available measurements depend on the signal. Several modes can use
Expect. Off leaves the mode out. Older `enabled: false` settings are ignored and leave the mode in Detect; replace
them with `mode: off` if you want it off. A bare mode entry also uses Detect. See
[mode migration](../features/analysis/mode-migration.md).
