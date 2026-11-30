# Run the workbench on a test source

The test source is a fake dongle that gives the same stream every time. Use it to profile the page before and after
a change, to take screenshots, or to run end-to-end checks without a radio. It is the demo source (the header shows
"Demo"), so it never opens the dongle and the recorder still writes real runs to the data folder you give it.

Always use a temporary data folder and a free port:

```bash
dir=$(mktemp -d)
.venv/bin/sdr-workbench --config "$dir/config.json" --data "$dir" serve --port 0 --demo-scenario scenarios/two-keyups.json
```

Open the address and token it prints, then press Start. The scene plays at the sample rate in real time and loops
until you stop.

## Three ways to choose the stream

| Flag | Plays |
| --- | --- |
| `--demo` | The built-in scene: one voice key-up, one data frame, then quiet |
| `--demo-iq FILE` | One `iq.u8` capture on a loop. If a `meta.json` sits beside it, its `sample_rate` must match the run's sample rate (the Capture sheet), or the recording fails with a plain message. The tuning is not changed: set the same frequency yourself if you care |
| `--demo-scenario FILE` | A scenario file, below. Implies `--demo` |

## Scenario files

A scenario is JSON: `{"segments": [...]}`. Segments play in order, then the whole scene loops. Every segment but a
capture needs `seconds`. Levels are in dB against a 45-count carrier; `0` is a strong signal and `-10` is ten dB down.

| `type` | Other keys (defaults) |
| --- | --- |
| `noise` | `sigma` (1.2) |
| `carrier` | `offset_hz` (0), `level_db` (0), `sigma` |
| `fm` | `tone_hz` (1000), `deviation_hz` (2500), `offset_hz` (0), `level_db` (0), `sigma` |
| `capture` | `path` (relative to the scenario file), `start_s` (0), `seconds` (to the end), `level_db` (0) |

Add `"seed"` to a noise, carrier or fm segment to change its noise; by default each uses its position, so a scenario
always renders to the same bytes. `description` and any other top-level key is ignored.

Examples in `scenarios/`:

- `two-keyups.json`: noise, a 2 s FM key-up, noise, a second key-up 10 dB down. Needs nothing else.
- `carrier-and-fm.json`: a dead carrier, then an FM key-up 6 dB down.
- `captures-mixed.json`: needs real captures. Link a folder of them as `scenarios/captures` (it is git-ignored),
  for example `ln -s <folder holding the capture folders> scenarios/captures`. The captures must be at the run's
  sample rate (240 kHz for the owner's).

```bash
.venv/bin/sdr-workbench --config "$dir/config.json" --data "$dir" serve --port 0 --demo-scenario scenarios/captures-mixed.json
```

For a test, `scripts.demo_shot.start_server(demo_scenario=path)` starts the same thing on a free port.
