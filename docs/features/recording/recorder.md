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

The controller passes `--demo-iq <file>` when the server was started with that option. The child writes its
diagnostics to `rtl.log` through stderr. The default librtlsdr path skips the first two buffers while the tuner
settles and selects the nearest supported tuner setting for manual gain. When the library cannot load, the child
runs `rtl_sdr` with a fixed argument vector and reads its stdout in the same buffer format.

The child writes I/Q bytes to `iq.u8` and atomically replaces `rec.json` on the first buffer, about once per
second and on exit. The first buffer's Unix timestamp anchors marker times. The monotonic elapsed clock drives
the expected sample count and the gap check. The expected count is the sample rate multiplied by elapsed time,
rounded down. The gap threshold is strictly greater than one buffer after previously counted losses are
subtracted. Clipping counts individual bytes at 0 or 255.

The watcher reads `rec.json` about once per second and publishes the revisioned `recording`, `recorder` and
`error` parts. `recording` carries the run reference, clock, byte count, disk usage and remaining time.
`recorder` carries the source, gain, warnings, per-second clip fraction and gap summary. The browser reads run
metadata from `GET /api/runs/current` and initial inputs from `GET /api/dongle/defaults`.

Stop sends SIGTERM to the recorder's process group. If it is still running after five seconds, the watcher sends
SIGKILL. `RecordingController.on_exit` reads the final counters if available, records the actual IQ file size
and final run state, and makes a saved IQ file read-only. A killed child leaves its last snapshot intact. Runs
left in the recording state when the server restarts are marked interrupted.

## Try the demo

```bash
demo_dir=$(mktemp -d)
.venv/bin/sdr-workbench --config "$demo_dir/config.json" --data "$demo_dir" serve --demo --port 0
```

Open the printed pairing link. Start and stop a free run, then inspect `runs/default/<id>/` in the temporary data
directory. To show the busy error, restart the same command with `WORKBENCH_DEMO_FAIL=busy` set and start another
run. This test hook exits the demo recorder before the first sample.
