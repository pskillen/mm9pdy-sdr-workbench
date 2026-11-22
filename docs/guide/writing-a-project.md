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
  "workbench": ">=0.1,<0.2",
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
| `decode-profiles/name@2.json` | Your own decode profiles (see the [decode profile reference](../reference/decode-profile.md)). |

## Rules worth remembering

- **Use names, not values, for secrets.** An action lists the environment variable names it needs, such as
  `"env": ["LAB_SRC"]`; the workbench reads the values from the environment it was started in. A token or password
  must never be written into a project file.
- **Commands are argv lists.** `"argv": ["python3", "tools/send.py", "--repeat", "6"]`, never one string and never
  through a shell (`bash -c` is warned about). Give the working directory as `cwd`; `{project_dir}` is the project
  folder and `{run_dir}` the run's own folder.
- **Tools with their own Python run as actions.** Code that needs its own virtual environment or imports from another
  repository cannot be an analyser, because analysers run with the workbench's Python. Run it as an action with that
  environment's interpreter as `argv[0]`, and let it write a results file under `{run_dir}`.
- **Declare tags before using them.** A tag's values are listed once under `tags`; every marker, step and test that
  names a value is checked against that list. `bandwidth` is reserved and takes numbers in hertz only.
- **Gain `0` means automatic gain**, not 0 dB. Write `"auto"`, or a manual gain above 0.
- **Pin the firmware** you test with `firmware: {name, expects}`. The page shows it and every run records it. It is
  not checked unless the project has a step that checks it.
- **A run snapshots the project** when it starts. Edit the folder while recording and nothing changes for that run;
  the page says "changed on disk" and the next run uses the edit.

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
- The **pins line** under the state band says whether the project was made for this workbench version (green) or
  not (amber: the project opens read-only, with the reason) and shows the firmware you pinned as shown only.

## What runs today

Free runs under the project (its frequency, dongle settings and markers), its decode profiles in the analysis of
every run, and the options for the built-in `levels` analyser. Your own analysers run on every key-up. Timelines, actions and tests are
read and validated but do not run yet, so a project can be written ahead of them.
