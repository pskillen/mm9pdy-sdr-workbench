# Recorder process

[Recording](README.md) · [Run folder reference](../../reference/run-folder.md)

`RecordingController` in `src/workbench/server/recording.py` validates each start, checks space and creates a run
with `RunStore`. Its lock serializes requests that start a run. The controller invokes the recorder in its own
process group with a fixed argument vector, including the requested source and validated settings. For example,
the default demo settings for a one-second run use this argument list:

```text
python -I -m workbench.recorder --source demo --freq 433350000 --rate 240000 --gain auto
--ppm 0 --dagc off --max-samples 240000 --offset 50000 <run-dir>/iq.u8
```

The controller passes `--demo-scenario <file>` when the server was started with that option; see
[the test source](../../guide/test-source.md). It passes `--demo-iq <file>` when the server was started with that option. It uses an internal
`--wait-for-start` flag so the child waits to open the IQ file until the controller has saved its process
and process group IDs in `run.json`. If the start pipe closes before that signal, the child exits. The child writes its
diagnostics to `rtl.log` through stderr. The default librtlsdr path skips the first two buffers while the tuner
settles and selects the nearest supported tuner setting for manual gain. When the library cannot load, the child
runs `rtl_sdr` with a fixed argument vector and reads its stdout in the same buffer format.

A timeline run starts the child with `--armed`. Armed, it opens the device and starts reading at once, writes
`rec.json` with `state: "armed"` on the first buffer, and then discards every buffer until it receives `SIGUSR1`
(sent to the child only, never its process group, so an `rtl_sdr` grandchild is left alone). From the next buffer it
writes samples, and the counters, the first-buffer timestamp and the capture clock start there. `SIGTERM` still stops it,
armed or not. The controller waits for the armed state before `Start` returns: a dongle that is busy or missing makes
the start fail with that message and leaves no run folder. The demo source keeps its place in the scene while armed,
so the scene begins when the window opens. See [timelines](../timelines/README.md).

The child writes I/Q bytes to `iq.u8` and atomically replaces `rec.json` on the first buffer, about once per
second and on exit. The first buffer's Unix timestamp anchors marker times. The monotonic elapsed clock drives
the expected sample count and the gap check. The expected count includes the first buffer's samples plus the
sample rate multiplied by elapsed time, rounded to the nearest sample. The gap threshold is strictly greater
than one buffer after previously counted losses are subtracted. Clipping counts individual bytes at 0 or 255.

The watcher reads `rec.json` about once per second and publishes the revisioned `recording`, `recorder` and
`error` parts. `recording` carries the run reference, clock, byte count, disk usage and remaining time.
`recorder` carries the source, gain, warnings, per-second clip fraction and gap summary. Its `gapless` object
includes `ok`, cumulative `missing_s`, the latest gap's `at_s` and the gap `count`. The browser reads run
metadata from `GET /api/runs/current` and initial inputs from `GET /api/dongle/defaults`.

Stop sends SIGTERM to the recorder's process group. If it is still running after five seconds, the watcher sends
SIGKILL. An `rtl_sdr` error or non-zero exit still produces a recorder error when Stop arrives during exit.
`RecordingController.on_exit` reads the final counters if available and makes a saved IQ file read-only before
writing the final size and state atomically. If saving fails, the current-run response retains the terminal
state in memory, the page shows an error, and the next Stop or Start retries the save. Start requires that
save to succeed. A killed child leaves its last snapshot intact.

On restart, recovery checks a recording run's saved process identity against the Linux process command line
and the exact IQ path. It sends TERM to a matching recorder group and escalates to KILL if the recorder
is still there after a short wait. Recovery then makes the IQ file read-only and marks the run interrupted.

## Try the demo

```bash
demo_dir=$(mktemp -d)
.venv/bin/sdr-workbench --config "$demo_dir/config.json" --data "$demo_dir" serve --demo --port 0
```

Open the printed pairing link. Start and stop a free run, then inspect `runs/default/<id>/` in the temporary data
directory. To show the busy error, restart the same command with `WORKBENCH_DEMO_FAIL=busy` set and start another
run. This test hook exits the demo recorder before the first sample.
