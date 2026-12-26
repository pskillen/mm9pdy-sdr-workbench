# Writing an analyser

A project's own analyser is one Python file and a note: `analysers/<name>.py` and `analysers/<name>.md`. The workbench
runs it on every key-up of a run, beside the built-ins, and keeps its answer in the analysis revision. A crash in it
never hides another result. The full rules are in the [analyser contract](../reference/analyser-contract.md); this page
is the short path for an agent or a person writing one.

## A minimal analyser

`analysers/mean_deviation.py`:

```python
"""Mean absolute frequency deviation of a key-up, in hertz."""

import numpy as np

from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["audio"]  # keyup.audio: instantaneous frequency in Hz at 48 kHz


def analyse(keyup, ctx):
    start, stop = keyup.audio_core
    freq = keyup.audio[start:stop]
    mean = float(np.mean(np.abs(freq - np.median(freq))))
    limit = ctx.options.get("max_hz", 3000)
    return {
        "values": {"mean_abs_dev_hz": round(mean, 1)},
        "units": {"mean_abs_dev_hz": "Hz"},
        "verdict": verdict("pass" if mean <= limit else "fail", f"mean deviation {mean:.0f} Hz, limit {limit} Hz"),
    }
```

`analysers/mean_deviation.md`, the sidecar: what it measures, what it returns and which options it reads.

```markdown
# mean_deviation

Mean absolute deviation of the demodulated signal from its median, over the key-up. Returns `mean_abs_dev_hz` and a
verdict against the option `max_hz` (default 3000).
```

The median in this example is fine for a steady tone. For 4-level FSK (M17, DMR) it can sit
hundreds of hertz from the true centre, so a level fitted after removing it reads about 2 % low: remove the mean of the
fitted levels instead.

Switch it on and set its options in `project.json`; an analyser with no entry runs with no options:

```json
"analysers": {"mean_deviation": {"options": {"max_hz": 2800}, "timeout_s": 30}}
```

## What you can use

- **numpy, scipy and `workbench.sdk` only.** Any other import fails with "missing module x". If you need another
  Python environment, write an action that produces a results file instead of an analyser.
- `keyup.iq` (complex64, the channel at DC, full sample rate), `keyup.audio` (float32 hertz at 48 kHz) and the
  built-ins' answers in `keyup.values["levels"]`, `["fsk2"]`, `["fsk4"]`. Ask only for what you use in `NEEDS`.
- Values are numbers, booleans, null or short text. Longer data goes in `series` (at most 20,000 points each),
  `table`, `images` (PNG or SVG written to `ctx.out_dir`) or `density`.
- A long key-up cannot be held whole: use `keyup.iq_chunks(seconds)`. The process is limited to 2 GiB of memory and
  60 s (set `timeout_s`, at most 600).
- **Accumulate in float64.** `np.cumsum` of a float32 array over millions of samples silently breaks a moving
  average. Use `workbench.sdk.smooth_mean(x, n)` or `np.cumsum(x, dtype=np.float64)`.

## Test it without a dongle

`analysers/mean_deviation_test.py` is a stdlib `unittest` file built on the synthetic IQ the SDK provides:

```python
import unittest

import mean_deviation

from workbench.sdk import synthetic


class MeanDeviation(unittest.TestCase):
    def test_a_loud_tone_fails_a_low_limit(self):
        iq = synthetic.tone_burst(0.5, 0.3, offset_hz=0.0, deviation_hz=2500.0, tone_hz=1000.0)
        keyup, ctx = synthetic.make_keyup(iq, options={"max_hz": 500})
        self.assertEqual(mean_deviation.analyse(keyup, ctx)["verdict"]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
```

`synthetic.make_keyup` detects the key-up in the synthetic capture and hands you the same `keyup` and `ctx` the
workbench would; `synthetic.fsk_frame(profile, length, seq, bitrate)` builds a 2-FSK frame from a decode profile.

For analog fixtures, use `synthetic.am_voice` to set AM depth and carrier offset and
`synthetic.ssb_voice` to set USB or LSB, pauses and leakage. Both build repeatable IQ.

### Built-in values and references in a test

An analyser that reads another analyser's values (`keyup.values["fsk4"]`, `keyup.values["levels"]`) gets them in a test
only for the built-ins you name. `builtins` takes any of `levels`, `spectra`, `audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn` and `dpmr` (the default is
`levels` and `fsk2`; `builtins="all"` runs every one). The list is the full set that runs, not an addition to the
default. `builtin_options` gives a built-in its options; specifying `dmr` or `m17` by name lets it measure a valid clock without sync. A built-in that has no result for the key-up (the
`fsk4` gate turned it away, as it does a voice key-up) is left out, as in a run. Naming `am` or `ssb` explicitly lets a self-test measure an idle AM carrier or try
a fixed SSB sideband. For example, pass `builtins=("ssb",), builtin_options={"ssb": {"sideband": "lsb"}}`
to `make_keyup` with a known LSB tone. With `builtins="all"`, enabled AM and SSB project entries and options
passed directly in `builtin_options` request explicit gating for those modes. FM uses the same Detect and Expect gates as a run: naming FM or setting its mode to `expect` requests measurement, while Detect skips a key-up with confirmed digital frame sync.

```python
import unittest

import eye_gate

from workbench.sdk import synthetic


class EyeGate(unittest.TestCase):
    def test_an_open_eye_passes(self):
        iq = synthetic.fsk4_burst(0.5, 0.3, snr_db=35)
        keyup, ctx = synthetic.make_keyup(iq, builtins=("levels", "fsk4"))
        self.assertGreater(keyup.values["fsk4"]["eye_open"], 0.5)
        self.assertEqual(eye_gate.analyse(keyup, ctx)["verdict"]["status"], "pass")

    def test_the_lab_table_is_there(self):
        keyup, ctx = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0))
        table = ctx.reference("table")  # the project file `analysers.eye_gate.references` names, as in a run
        self.assertTrue(table.is_file())
        self.assertTrue(table.is_relative_to(ctx.project_dir))
```

Under `sdr-workbench selftest` the test sees what a run of the project would: `ctx.references` and `ctx.options` are
the analyser's `references` and `options` from `project.json`, `ctx.project_dir` is the project folder (so a test never
needs to know the folder layout), and the built-ins get project mode selections and options such as
`analysers.levels.options.silent_rms_hz`. What the test passes wins: `options=` replaces the project's options,
`builtin_options=` replaces one built-in's options, and `references={"table": path}` is merged over the project's (a name
you give replaces that name); a file that is not there raises `ValueError`. A built-in that raises leaves no values and
issues a warning, as a failed built-in has no values in a run. Outside `selftest` (running the test file yourself with
`python -I -m workbench.sdk.selftest`, say) there are no project settings: `ctx.references` is empty and
`ctx.project_dir` is `None`.

Then:

```bash
sdr-workbench validate <project folder>     # the file parses, has VERSION and analyse, a sidecar, valid settings
sdr-workbench selftest <project folder>     # runs every analyser's test, no dongle; exit 1 on a failure
```

## How your output looks

Every result becomes a **card** in the Inspector, under the lanes, with your name, a *custom* badge, your `VERSION`,
its status and the verdict you cast (see [analyser cards](../features/plugins/cards.md)). What you return decides what
is on it:

- `values` and `units`: a table. Booleans show as yes / no chips, a missing value as a dash.
- `series` with `x`, `x_unit` and `y`: a small plot with axis labels (`unit`, `x_unit`). Use it for a response curve or
  a histogram.
- `series` with `t0`, `dt` and `y` **and** its name in `LANES`: a lane of its own on the shared time axis, under the
  built-in lanes and labelled with your analyser's name, zooming with the others. A time series not named in `LANES`
  is plotted on the card against seconds.

  ```python
  LANES = ["level"]  # the series named "level" gets a lane
  ```

- `images`: each `{file, caption}` (a PNG or SVG you wrote to `ctx.out_dir`) is shown inline with its caption; click
  to open it larger. An SVG is shown as a picture only, so it may not hold script.
- `table`, `notes` and `density` (a 2-D histogram, drawn like an eye) appear on the card too.

If your analyser raises, its card turns red in place with the last 40 lines of its log and a **Re-run** button; the
other cards are untouched. After you fix the file and bump `VERSION`, **Re-run** makes a new revision with just your
analyser run again. If you edit the file and forget to bump `VERSION`, the card says STALE ("file changed but VERSION
was not bumped").

## When it changes

Bump `VERSION` whenever the behaviour changes. A run analysed with an older `VERSION` shows the result as **stale**
("VERSION changed from 1.0.0 to 1.1.0"); a changed file with the same `VERSION` is stale too ("file changed but
VERSION was not bumped"). Analyse the run again to refresh it.

## A known answer from a project file

To compare a key-up with a vector you know was transmitted (a lab table of the bits or samples a radio sent), put the
table in the project and name it as a reference. The workbench checks the path (inside the project folder, a plain
file, at most 64 MB) and hashes the file, so editing the table makes the results stale.

```json
"analysers": {"lab_ber": {"references": {"table": "data/lab-table.json"}}}
```

```python
def analyse(keyup, ctx):
    table = json.loads(ctx.reference("table").read_text())
    ...
```

The workbench does not ship a bit-error-rate block against a lab table; write it as the project's own analyser.

## Not allowed, and why

Nothing is imported by the workbench itself and no page or request can add code: an analyser is only a file in a
registered project folder. It runs as your user (this is robustness, not a sandbox), so write only what you trust.
See [plug-in isolation](../features/plugins/isolation.md).
