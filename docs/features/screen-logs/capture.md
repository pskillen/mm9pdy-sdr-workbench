# The phone capture sheet

On a phone, a `screen-log` step's main button is **Open camera**. It opens a full-height **capture sheet** over the run
column: the live rear camera, the radio screen's outline drawn over it, and one large **Capture screen** button. The
owner pages the radio with one hand and presses Capture with the other thumb; every press uploads one photo at once,
the server reads it in the background, and the log so far builds under a strip of thumbnails. The desktop keeps its
[panel](README.md) with **Submit**; a phone with no live camera uses **Take a photo** instead (below).

Nothing is saved without a tap: there is no auto-capture and no "hold steady" hint, and the camera runs only while the
sheet is open and visible.

Both the capture sheet and **Review** show the same reader status line as the [desktop panel](README.md).

## The sheet, top to bottom (390 × 844)

| Part | What it does |
| --- | --- |
| Header (48 px) | **‹ Step** closes the sheet and keeps the draft (Escape does the same). The step's title. **■ Stop…** opens the same "Abort this run" reason dialog as the step card. |
| Run line | `● REC 21:41 · 446.006 MHz · step 12 of 30`, the recording's clock and tuning. |
| Camera frame (full width, 300 px) | The live picture, filling the frame (`object-fit: cover`). Over it, the outline: 72 % of the frame's width, centred, at the preset's shape, with corner ticks. The preset's ignored bands (title bar, soft keys) are hatched and labelled "ignored", the rows region is outlined with a line at each row's pitch and the badge column boxed and numbered, and everything outside the outline is dimmed. **1× · 1.5× · 2× · 3×** zoom chips sit top right; "Line the screen up with the box" and the zoom now (`2.0×`, `2.0× digital`, `· focus ✓`) sit along the bottom. |
| Strip | One thumbnail per photo with its row range and a mark (✓ read, … reading, ! not read, ✎ a row edited, ↑ still sending), then a dashed "next 13–16". A tap opens the photo in the figure pop-up. |
| Log so far | The merged rows, newest in view: `Log so far · 12 rows · 1 reading · 2 to check`. |
| Row of three | **↶ Undo last** (the newest photo, the unsent one first), **Clear…** (asks again as "Clear 3?"), **Review ▸ 12**. |
| **Capture screen** | Full width, 80 px, above the safe area. |

**Why Capture is at the bottom and Stop at the top.** A thumb rests at the bottom of the screen, so the button used
dozens of times is there, full width so a miss costs nothing. **■ Stop…** and **‹ Step** sit as far from it as the
phone allows, and Stop also asks for a reason, so a stray thumb cannot end the run.

A press flashes the frame white for 120 ms and vibrates for 30 ms where the phone can.

## Zoom and the digital fallback

The sheet asks for 1920 × 1080 and checks what the camera delivered after every start (a phone delivers 1080 × 1920,
portrait; a browser that fell back to a low size is asked again, and a frame still under 1280 px says "Low resolution
camera").

- **Zoom starts at 2.0×** and is remembered for this browser (`localStorage`, one value per browser family, such as
  `sdr-workbench.camera.zoom:chrome`);
  a page that cannot use storage just starts at 2.0× each time. 2× is the default because
  on a real phone (Chrome 157 on Android 17, zoom 1 to 7 in steps of 0.1, applied as a constraint) a D890's LCD
  hand-held at 2× fills about two thirds of the frame width, which is the size of the outline.
- **The camera's own zoom** is used where the track reports a range (Chrome on Android: 1 to 7 in steps of 0.1), set
  with `applyConstraints({advanced: [{zoom}]})` and clamped to that range. A browser that refuses the constraint is
  never an error: the zoom falls back to digital.
- **Digital zoom** is used where the track has no zoom (Firefox), or refuses it. The page scales the video about its
  centre, the chip reads "2.0× digital", and the shot is the middle part of the frame that is shown, so the outline
  still falls inside the photo that is sent.
- **Pinch** on the frame zooms continuously (up to the camera's own maximum, or 4× digital); the zoom where the fingers lift is remembered.
- There is no torch button: the LCD is backlit.

The upload carries the real zoom (`2.0`), the size of the photo sent and the outline's rectangle in it, so the server
and a later reader know where the screen is.

## Focus

A tap on the frame sets the point of interest and asks for single-shot focus (1.5 s, then continuous again), with a
ring where you tapped and "focus ✓" in the readout when the camera took it. Browsers that offer no focus control
ignore the tap.

## States

| State | What the frame shows | Capture |
| --- | --- | --- |
| Starting slowly | "Getting the camera ready…" with a spinner, after 600 ms | Off until the first frame |
| Not a secure page | "The camera needs the secure link" and how to reach it (the https link from **Pair phone** and the one-off certificate, see the [phone camera guide](../../guide/phone-camera.md)) | Becomes **Take a photo** |
| No camera API or no camera | "This browser has no camera here" | Becomes **Take a photo** |
| Permission denied | "Camera blocked. Allow it in the site settings (padlock → Permissions → Camera), then try again", **Try again** and **Take a photo instead** | Off |
| Camera busy | "Another app is using the camera", **Try again** | Off |
| The camera did not start | "The camera did not start", **Try again** | Off |
| Page hidden | The camera stops; it restarts when the page returns ("Getting the camera ready…") | |
| No reader set up | The log area says "No reader is set up: type the rows in Review" | Works: photos are kept |
| Not connected | A red "Not connected to the workbench · retrying" band over the frame | Works: shots queue |
| A shot not read | "Screen 2: <why>. Open Review to read it again or type it." | Never blocked |
| Step finished elsewhere | The sheet closes, and the run column says "This step is finished. The last screen was kept in the run folder." (or just "This step is finished." if nothing was captured) | |
| Disk cap or other refusal | The server's own words in a toast at the top; the sheet stays | |

A phone on Android 17 or later needs the system **Local network** permission for Chrome before any page loads; the
[phone camera guide](../../guide/phone-camera.md) says where.

## The upload queue and going offline

Each press gets a client id and is queued in the page's memory, then uploaded one at a time in the order taken. Up to
10 shots can wait; then Capture says **Waiting to send** until some arrive. A shot that gets no answer (the Wi-Fi
dropped, the server restarted) stays queued with a ↑ on its thumbnail and is sent again when the socket reconnects and
every few seconds; the server answers a repeated client id with the shot it already kept, so a retry never makes a
second one. Leaving or reloading the page while shots are unsent asks first. A shot the server refuses for a reason
that will not change (too large, the disk cap) is dropped with the server's message; a refusal because the step has
finished keeps the photo in the run folder, closes the sheet and says so, and the step's other waiting shots are sent
on and kept the same way. A request that gets no answer for 30 seconds is given up and sent again later, so one stalled
upload does not hold the others. **Undo last** on a shot the server stored but whose answer was lost also removes it
from the queue, and **Clear** waits for a shot on its way, so neither brings a photo back. The queue lives in memory
only: closing the tab with shots unsent loses them.

## Take a photo

Where the page has no live camera (not secure, no camera API, or the owner prefers it), **Take a photo** opens the
phone's camera app (a hidden `<input type="file" accept="image/*" capture="environment">`). The photo goes into the
[aligner](README.md) to line the LCD up with the outline by hand, then **Add**; it is recorded with zoom `1.0`.

## Review

**Review ▸** opens the phone's version of the rows editor, full height:

- A header with **‹ Camera**, the row count and **■ Stop…**, the run line, and summary pills: "⚠ 3 to check · next ▾"
  (scrolls to the next row that needs a look), "row 12 twice ✓", "none missing" or "2 missing".
- The step's bind line (which key-up the answer is for).
- One group per photo: its title (`Screen 2 · rows 5–8 · read · Demo reader`), the photo cut to the preset's rows
  region with "⤢ tap to enlarge" (the figure pop-up), then that screen's rows in the same editor as the desktop panel
  (16 px, 44 px high) with the same marks, **Drop** and the readings to pick. A row seen on two screens sits with the
  first; gaps ("missing rows 6–7"), dropped rows and rows the reader could not number follow in a last block.
- **Edit as plain text** (and **Back to rows**) as on the desktop.
- A dock of **‹ Camera** and **Submit log** (52 px). Submit log does what Submit does on the desktop: it waits for an
  edit still being saved, refuses a row read two ways, and sends the log with the draft's revision. Screens still
  waiting to send go first: Review says "1 screen is waiting to send", and Submit log sends them and waits until the
  draft shows them. If one cannot be sent (the connection is down), the sheet says so above the dock and the log is not
  submitted; press Submit log again when the connection is back. A refusal from the server ("A new screen arrived;
  check it, then submit") is shown on the sheet in the same place.

The capture and review sheets are modal dialogs: nothing behind them can be reached by touch or the keyboard, and the
Stop and aligner dialogs open over them.

## Known gaps

See [screen logs](README.md#known-gaps).
