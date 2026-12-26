# Live feed

The authenticated `/api/ws` feed normally publishes one waterfall frame per 20 ms of captured samples.
The phone sends `{"type":"wf_every","n":2}` to receive every second live row. The hub accepts 1, 2 or 3
per connection and defaults to 1. The initial `hello` can arrive before this subscription is applied.
A client with `n` receives row `r` of the run when `(r - 1) % n == 0`, in the snapshot and in the live stream
alike. Because a thinned client could otherwise miss the row on which a transmission starts or ends, the hub
sends the newest row ahead of every `onair` event it has not already delivered.

## Waterfall frame

A binary `wf` frame is 153 bytes, little-endian.

| Byte offset | Type | Field |
| --- | --- | --- |
| 0 | u8 | Kind (1 for waterfall) |
| 1 | u32 | Row sequence, starting at 1 per run |
| 5 | f32 | Time in seconds on the capture clock |
| 9 | i16 | SNR in centidB |
| 11 | i16 | In-channel power in centidB |
| 13 | u8 × 140 | FFT bins from low to high frequency, normalized to the display floor |

The page shows its RX level and SNR from the newest frame (the level is the frame's in-channel power plus the constant
difference between `level_dbfs` and `power_db` in `state.live`) and
[steadies them for display](../features/live-view/README.md#steadied-readings). The frame carries the raw readings.

The hub keeps 400 frames. `hello.wf` contains up to 40 complete frames encoded as base64 strings, oldest
first. `hello.seq.wf` counts publications across runs. `hello.live_run` identifies the displayed run
as `project/id` and is null until the first live run. An ordered `wf_reset` event carries the new `run`
before the first frame or live event of that run.

## Access

`hello.access` is `{"auth", "public"}`: `auth` is the [sign-in mode](../features/public-url/README.md#sign-in-modes)
of the public address (`token`, `cloudflare` or `off`) and `public` is whether this socket came in on the public
address. The page offers pairing only where the token is the proof (`auth` `token`, or not `public`).

## State and events

- `state.project.value` provides the project ID, name and marker definitions.
- `state.live.value` reports the current and peak SNR (`snr_db`, `peak_snr_db`), the in-channel power (`power_db`,
  relative), the channel level against full scale (`level_dbfs`, from the same window; a full-scale complex tone reads
  0), frequency bounds in Hz relative to channel centre, and the completed key-up count.
- `onair` events and `state.onair.value` carry `{on, t}` for transitions and snapshot recovery.
- `keyup` events carry `{live_id, t0, t1, tags, step, marker}` plus the event envelope. IDs start at 1
  per run. `tags` is currently an empty object and `step` is null.

`GET /api/runs/current/live-keyups` returns completed live key-ups in capture order. An optional
`run=project/id` query limits the response to that run so a reconnect read cannot mix key-ups from
different runs. The current run takes precedence. Its completed key-ups stay available after stopping
until another run starts. The page asks for them only for the run it follows: after a reload it does not
recover an older run's waterfall or key-ups.

`POST /api/runs/current/markers` takes a key or text and a nonce. The browser also sends the displayed
run as `run: "project/id"`. The server checks it before saving or replaying the marker.
