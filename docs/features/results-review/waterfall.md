# Waterfall explorer

One run's `iq.u8` as captured: the full width the dongle recorded (±rate/2 round its centre), any window of time,
recomputed by the server for whatever the zoom needs. It is for what the Inspector's channel-wide lanes cannot show:
a spur pair beside a carrier, a fixed line from the dongle, the comb a key-down leaves. It is a derived view:
nothing is written to the run or its revisions, so results stay immutable.

The page is **`#/waterfall`**, a full page rather than a modal, opened from three places:

- the **Waterfall** link on the Inspector's RF lane, which opens on that key-up and its gap;
- the **Waterfall** link in the run header (the Bench, and a run opened from Runs), which opens on the whole run;
- an address.

## What is on the page

- **The picture.** Frequency across, time up the side with the **newest at the top** (**Flip time** reverses it).
  A key-up's start and end are dashed lines labelled `k8` and its tags; a recorder gap is a hatched line. **DC**
  marks the tuner centre (`-offset_hz` from the channel) and **mirror** the carrier's image across it
  (`-2 x offset_hz`), the two lines most often mistaken for a signal.
- **Axes.** Seconds from the start of the key-up that holds the middle of the view (plain file seconds outside one).
  Frequency is **from carrier** when a key-up holds the middle of the view (the channel offset minus that key-up's
  measured offset), otherwise **from channel**.
- **The spectrum strip** under it: the mean and the max of the rows on screen, dBFS on the left and dBc on the right
  against the median carrier level of those rows.
- **The readout** under that (above the picture on a phone, so a tap's reading is on screen), for the point under
  the pointer or the last tap, read again when a new picture arrives: "+4.21 s from key-up 8 start ·
  +17.42 kHz from carrier (433.417 838 MHz) · −71.5 dBFS · −49.8 dBc". Outside a key-up the time is plain and the
  frequency says "from channel"; a row with no carrier says "no carrier", a row at a recorder gap says so, and "≤"
  marks a cell at the floor (−127.5 dBFS).
- **The note line**: "4096-point FFT, 58.6 Hz bins, 4 frames averaged per row (17 ms)" and any sentences the server
  added (below).

## Controls

| Control | What it does |
| --- | --- |
| **Whole run**, **Key-up + gap**, **±35 kHz**, **Full width** | Time and frequency presets. Key-up + gap opens the key-up nearest the middle of the view with the three seconds before it (but not the previous key-up) and half a second after, at ±35 kHz from the channel. |
| **FFT** | **Auto** (the label shows what it chose, "Auto: 4096 · 58.6 Hz") or 256 to 65536. |
| **Rows** | **Average** (the power mean of a row's frames) or **Peak** (the per-bin max). |
| **Colour** | **Auto**, or two dBFS fields; **Lock** pins the scale (below). |
| **Flip time** | Oldest at the top. |

Mouse and touch: Ctrl+wheel zooms time round the pointer, **Shift+wheel** zooms frequency, a drag pans both, a
two-finger pinch zooms both, a tap reads out, a double click returns to the view the page opened on. Keys: `+` and
`-` zoom time, the arrows pan, `[` and `]` step to the previous or next key-up (the Key-up + gap window, with the
frequency kept). Pointer gestures are sent 150 ms after the last one; the picture is stretched meanwhile and
replaced when the new one arrives. The previous request is cancelled, and the last four pictures are kept by URL.

### The colour scale and its lock

Auto is the 5th percentile to the maximum of the picture, in dBFS, leaving out rows at a recorder gap, so it moves
as you zoom. **Lock** keeps the scale and **pins the FFT size**: bin width sets how much noise a bin holds, so the
same colours mean the same level only at the same bin width. The FFT control is disabled with a title saying to
unlock first, and the note line says what the scale is, for example "−92 to −60 dBFS per 58.6 Hz bin". The lock
(`{lo, hi, nfft}`) is in the address and in the browser's local storage (`sdr-workbench.waterfall.lock`), so the
next key-up or run opens on the same scale. A lock without an FFT size (an address edited by hand) pins the size of
the first picture it draws.

### The phone

A view only: the picture and strip take the full width; the controls are a **Controls** sheet with the presets,
**Flip time** and **Lock** on or off (no number fields, no FFT choice). Pinch zooms, one finger pans, a tap reads
out. The page does not scroll sideways.

## The address

`#/waterfall?run=<project>/<id>&rev=&k=&t0=&t1=&f0=&f1=&nfft=&row=&scale=<lo>,<hi>&lock=1&flip=1`

`run` is required; the rest are optional. `t0`/`t1` are file seconds and `f0`/`f1` Hz from the channel; they are
rounded (1 ms, 1 Hz) so a repeated view repeats its request. With `k` and no view the page opens on that key-up and
its gap. The page writes the full view back with `history.replaceState`, so a copied link reopens the same picture.
`rev` selects the revision whose key-ups are marked (the run's current one when it is left out); the picture itself
comes from the capture, not from a revision.

## How the server makes it

`GET /api/runs/{project}/{run}/waterfall` (and `/api/runs/current/waterfall`) answers with a JSON body holding
base64 levels; the code is `src/workbench/analysis/waterfall_view.py`. Parameters: `t0`, `t1` (file seconds, default
the whole run), `f0`, `f1` (Hz from the channel, default the full span `[-rate/2 - offset_hz, rate/2 - offset_hz]`),
`rows` (1 to 1200, default 600), `cols` (16 to 2048, default 1024), `nfft` (`auto` or a power of two from 256 to
65536) and `row` (`mean` or `max`).

- **The clock and gaps.** Times are file-sample time, the clock key-up `t0`/`t1` use. The file is compact (a recorder
  gap removed), so a gap is an instant at a segment boundary, not a stretch of time: the body's `cuts` list each as
  `{t, missing_s}`. A frame never straddles one: it is shifted into the segment holding its centre, or dropped when
  that segment is shorter than the FFT. A row left with no frame is in `gap_rows`.
- **Auto FFT.** The smallest power of two whose bin is no wider than a column: `rate / nfft <= (f1 - f0) / cols`,
  between 256 and 65536. The full span at 1024 columns gives 1024; ±35 kHz gives 4096 (58.6 Hz); 16 kHz wide gives
  16384.
- **Rows and frames.** Row `i` covers `[t0 + i*dt, t0 + (i+1)*dt)` and holds up to 16 Hann-windowed frames spread
  evenly across it, combined by the row mode. A row is never given more than four times overlap, so a long FFT over a
  short window has fewer rows than asked for, and the body says so ("Rows limited to 13: a row is never finer than a
  quarter of the FFT length.").
- **Budget.** At most 2^25 samples are FFT'd per request: fewer frames per row first, then fewer rows. The body says
  so ("Sampled 12 % of the capture in this view: a brief event between frames can be missed." and "Rows were
  capped at 488 to bound the work."). Other notes: "Time resolution is limited by the FFT length (17 ms).", "Zoomed
  past the bin width (58.6 Hz).", "3 rows fall at a recorder gap.". The server's `sampled` is the share FFT'd.
- **No mixing.** A bin at IQ frequency `f` is `f - offset_hz` from the channel; the channel sits at raw `+offset_hz`.
- **Max packing.** The bins in `[f0, f1]` are packed into columns by max, so a one-bin tone keeps its level when many
  bins share a column. Zoomed in past the bin width a column repeats its nearest bin.
- **u8 dBFS.** Levels are `round(-2 x dBFS)` clamped to 0 to 255: 0.5 dB steps, 0 is 0 dBFS, 255 is −127.5 dBFS or
  below. dBFS is referred to a u8 sample's full scale after centring (127.5) and the window sum, as the detailed
  spectrogram does.
- **dBc.** Per row the server finds the strongest bin within ±`bandwidth_hz`/2 of the channel and returns its level and
  offset (`carrier_dbfs`, `carrier_hz`, 0.1 dB), or `null` when it is not 20 dB over the row's median bin. The page
  reads dBc as a cell's dBFS minus its row's carrier. A tone on a bin centre reads its true level; between bins the
  Hann window reads up to about 1.4 dB low.
- **Gate and cache.** The work runs behind the same one-at-a-time gate as the detailed spectrogram: at most two
  requests wait, each up to 15 s, and any others get a 503 "Another spectrogram is being computed. Try again in a
  moment." (the page keeps its picture, shows the sentence and asks again for the newest view after 1, 2, 4 and 8 s; a
  request that waited behind the same view is answered from the cache once it holds the gate). Bodies are kept in memory
  up to about 64 MB, keyed by the window, band, size and mode. A run that is still recording is neither cached nor
  cacheable (`no-store`); otherwise the explicit address is immutable and `current` is `no-store`.
- **Errors.** 400 for an empty window or band after clamping and for a bad `nfft` ("The FFT size must be Auto or a
  power of two from 256 to 65536."), 404 for an unknown run, 409 "Could not read this run's capture." or "This run has
  no samples yet.", 422 for `rows` or `cols` out of range, 401 without the token.

Measured on a 166 s run at 240 kS/s (warm disk cache): the whole run at 1000 x 1024 about 0.7 s; a 30 s window at
±35 kHz about 0.3 s; 2 s at a 16384-point FFT about 0.15 s.

## Decisions

- A page, not a modal: the picture wants the screen, and its address is shareable.
- Frequency across and the newest rows at the top (**Flip time** reverses it).
- No tile pyramid: every view is one request computed from the capture, sized to the canvas.
- JSON with base64 levels, as the detailed spectrogram's body, rather than a binary format.
- Locking the scale also pins the FFT size, because a colour scale is only comparable at one bin width.
- Recorder gaps are drawn as lines, not as stretches of time, because the file holds no samples for them.

## Not done

See **Known gaps** in the [results review hub](README.md).
