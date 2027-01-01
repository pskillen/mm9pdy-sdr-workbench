# MM9PDY SDR Workbench

A receive-only RF test bench for checking what a radio actually puts on the air. A cheap SDR dongle (RTL-SDR)
records a channel while you key a radio; the workbench finds each transmission and measures it: level, SNR,
frequency error, deviation, spectrum, and demodulated audio you can play. Where a transmission carries data, it
tries to decode it.

It grew out of firmware-modification work on handheld amateur radios, where juggling several terminals and Python
scripts while keying a radio was impractical. The aim is a bench tool that stands on its own and serves any
narrowband analogue or simple-digital transmitter test: does it transmit, is it on frequency, is the deviation right,
does the audio come through, does the data burst decode, and is the second key-up the same as the first.

![The Bench after a free run: the results list on the left with two FM key-ups, the second flagged silent; the Inspector on the right open on key-up 1 with its level, SNR, offset and deviation readouts above RF, FM audio, FM deviation, SNR and clip lanes on one time axis](docs/guide/img/results-inspector.png)

> **Status:** version 1.1, in daily use on the bench. Recording, the live view, analysis, the Inspector, the runs
> library, Compare, projects and guided runs are all available, with measurements for FM, AM, SSB, 2-FSK data,
> M17, DMR, P25, NXDN, dPMR, YSF, LoRa and Meshtastic and MeshCore packets, and opt-in DTMF and text-message decoders. Start with the
> [user guide](docs/guide/README.md), or the [bench quick start](docs/guide/bench-quick-start.md) for real hardware.

## Principles

- **Receive only.** The workbench only listens: it records from an RTL-SDR dongle, which cannot transmit, and has no
  way to key a radio itself. A project can give it a list of commands to run during a test, for example to send
  traffic through a hotspot; those commands may make other equipment transmit, and the project that lists them is
  responsible for what they do.
- **Your machine, your LAN.** The workbench runs on your computer and can serve your phone on the local network.
  Every device needs a pairing token, including the computer running the server. By default access stays on your
  local network, with no accounts or cloud service. You can opt in to
  [publishing it through your own reverse proxy](docs/features/public-url/README.md); the workbench still never
  listens on a public address, and who may reach the proxy is yours to control.
- **One capture at a time.** The dongle is a single shared device.
- **Results stay put.** Live updates never disturb a clip you are playing or a section you have open.

## Quick start

```bash
uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e .
source .venv/bin/activate
sdr-workbench serve
```

Open the pairing link printed by the server, or run `sdr-workbench open` from another terminal.

Optional: to decode the **voice** of an M17 key-up the workbench uses the system Codec 2 library
(`apt install libcodec2-1.2`, or your system's package for `libcodec2`). Without it everything else works and
the key-up says the voice was not decoded. For an **MP3** of that voice as well as the WAV, install the LAME library
(`apt install libmp3lame0`); without it the WAV still works and the MP3 button is disabled with that reason.

For phone pairing, start the server with `sdr-workbench serve --lan <address>`, using your computer's LAN IP address.
A LAN address serves HTTPS with the workbench's own certificate authority; install it on the phone once, as the
[phone camera guide](docs/guide/phone-camera.md) shows.
Choose **Pair phone** in the browser header, or run `sdr-workbench pair` in a second terminal.
See the [browser guide](docs/guide/browser.md) for pairing and device controls.

## What works now

- A workbench listening on a LAN address serves HTTPS with its own private certificate authority (limited to
  private addresses), so a phone's browser treats the page as secure once the certificate is installed. Loopback
  stays plain HTTP.
- Reach it from outside the LAN, if you choose to: set `public_url` and put your own HTTPS reverse proxy in front,
  at the root of a host name or under a path such as `/sdr/`. See
  [public address](docs/features/public-url/README.md).
- Start and stop a free run from a desktop or phone. The band shows the capture clock, file size, remaining room,
  clipping and a summary of sample gaps. Each run saves I/Q and capture metadata together.
- Follow the live FFT, waterfall, SNR and **ON AIR** band while recording, with large **RX level** (dBFS), **SNR**
  and **Clip 1 s** readouts to set the gain by (a project's `gain_db` is only a starting point). Stamp numbered or
  free-text markers and see completed key-ups as they arrive. The phone has a dedicated **Live** tab.
- Stop a run and get a key-up results list: time, length, level, SNR, offset, peak and RMS deviation, with a
  `silent` flag on a carrier that carries no audio (a dead microphone or a faulty modulator) and a
  "clip 5.2 %" flag on any key-up where more than 1 % of the samples clipped. **Analyse now** gives a provisional list while still recording.
- Read a data burst: each key-up is tried against a decode profile (the built-in `bk4819-2fsk@1`, a 2-FSK frame
  with sync word, length and CRC) and the list shows "FSK 1200 · CRC ok · seq 3" or "no sync", marked **inferred**
  until a profile is verified.
- Inspect a key-up: click a row (or use the up and down arrows, or **◀ ▶** beside **Mark key-up**) and the **Inspector** opens beside the list with
  RF, clipping and mode-specific plots on one time axis. The audio spectrogram follows the selected playback
  source, including **Play raw FM**. Play one digital transmission or listen across the span in **Real time**
  or **Skip gaps**. Read the cursor spectrum alongside the whole-voice average and seek from the pinned strip
  on a phone. AM shows the signed envelope, SSB shows envelope power, and digital modes show symbols. LoRa and mesh show packet airtime and in-channel power. **Expand** on the RF or
  audio lane (FM, AM, SSB or decoded voice) opens a detailed spectrogram (11.7 Hz bins, Hz and dB scales, a readout under the pointer) to name a
  tone or a spur, and **Waterfall** opens the run's whole capture (full width, any time window, a lockable colour scale,
  dBFS and dBc readouts) to hunt for one. A strip above the
  list shows the whole capture; **Colour by** colours it and the list by table row, step, tag, verdict, mode or decoded source ID. Nothing on screen changes when a new analysis arrives until you press **Show**.
- Use **Run details** to edit the name and notes or check the recording settings without leaving Results.
  The wheel scrolls over plots. Use Ctrl+wheel to zoom.
- In **Detection settings**, preview key-up boundaries as you adjust the gap for this run.
  Stage **Mark key-up** spans together with **Analyse as** choices, including built-in modes switched off in the project.
  **Review** the changes, **Re-analyse** once, then **Show** the new revision. See [Review results](docs/guide/review-results.md).
- Keep and find your runs: **Runs** lists every run with its label, notes, length, key-ups and size, with a gauge
  against the disk cap. Search, rename, open a past run in Results and the Inspector, re-analyse it with progress,
  download its files, and delete one (asked first) or clear all (type `delete all`).
- Measure 4-level FSK at 4800 or 2400 Bd (NXDN48 and dPMR) with the [generic Eye card](docs/features/analysis/fsk4.md) and dedicated
  [DMR](docs/features/analysis/dmr.md) and [M17](docs/features/analysis/m17.md) cards. The mode cards add
  signalling, nominal deviation and BER to the eye figures. M17 adds decoded voice and speech level readings.
  DMR writes [voice frames](docs/reference/dmr-frames.md) and can play the audio from
  [your configured decoder](docs/guide/voice-decoder.md). The results list and Compare use the stored mode
  readings. See [checking a transmitter](docs/guide/m17-eye.md) and
  [updating a project that used the combined Eye card](docs/features/analysis/mode-migration.md).
- Measure analog FM voice: each FM voice key-up gets its carrier offset, peak and RMS deviation, the CTCSS tone or
  DCS code it carries, and the audio's bandwidth, hum and SNR, with warnings for over-deviation and a missing tone.
  The results list shows the tone or code. In the Inspector, play or download **Filtered** FM audio (the
  default) or choose **Original** to hear the signalling. Re-analyse older recordings to get both versions.
  Digital key-ups, dead carriers and noise get no FM result. See [fm](docs/features/analysis/fm.md).
- Measure full-carrier AM and USB or LSB. The Inspector shows AM modulation depth and over-modulation,
  or SSB sideband, occupied bandwidth and leakage when measurable. Play the demodulated audio in the main
  Inspector player or download the WAV from the mode card. See [AM](docs/features/analysis/am.md) and
  [SSB](docs/features/analysis/ssb.md).
- Inspect [Yaesu System Fusion](docs/features/analysis/ysf.md) key-ups. Read the C4FM eye, mode, DG-ID,
  checked callsigns and signalling errors. Expand the frame log for the received bytes. Listen to V/D 1 and V/D 2 with your
  [DMR decoder](docs/guide/voice-decoder.md) and Voice FR with your P25 decoder.
- Measure P25 Phase 1: each P25 key-up gets its C4FM eye and levels against the nominal ±1800 / ±600 Hz, the NAC,
  frame counts, talkgroup and unit IDs, encryption fields and a BER estimate. The IMBE voice frames are written
  undecoded ([P25 frames file](docs/reference/p25-frames.md)) and hand to your own decoder when you set one
  ([voice decoder](docs/guide/voice-decoder.md)); the Inspector's P25 card plays what it wrote. See
  [p25](docs/features/analysis/p25.md).
- Compare [four-level pulse shapes](docs/features/analysis/pulse-checks.md). P25 and NXDN eye readings show in the results
  list and Compare and go into `keyups.csv`.
- Measure NXDN: each NXDN48 or NXDN96 key-up gets its eye and levels against the rate's nominal (±1050 / ±350 Hz or
  ±2400 / ±800 Hz), the RAN, frame counts, the call's type and unit or group IDs, the cipher type and a BER estimate.
  NXDN48 and half-rate NXDN96 voice frames go to an [AMBE+2 frames file](docs/reference/nxdn-frames.md).
  Set up a [voice decoder](docs/guide/voice-decoder.md) to play the decoded audio in the Inspector's NXDN card.
  See [nxdn](docs/features/analysis/nxdn.md).
- Measure dPMR: each direct voice key-up (dPMR446, 2400 Bd) gets its eye and levels against ±1050 / ±350 Hz, the
  colour code, the called and own IDs as the spec reads them and as raw values, the call mode and format, frame
  counts and a BER estimate over the signalling. Everything is read through the standard receive
  filter; a plain RRC reading beside it shows when a transmitter looks off standard. Voice frames go to an
  [AMBE+2 frames file](docs/reference/dpmr-frames.md) for your [voice decoder](docs/guide/voice-decoder.md).
  See [dpmr](docs/features/analysis/dpmr.md).
- DMR, M17, P25, NXDN and dPMR acquire and decode each over independently when a key-up contains several transmissions.
  The Inspector plays joined spans on the capture clock, with silence between overs. The mode card and its downloads
  describe the primary over, and analysis saves available records and timings for each over.
- Choose which modes a project measures: each voice mode is Off, Detect or Expect. Detect checks for the mode; Expect
  also gives no-frame-sync diagnostics where possible. Back up an existing project before changing these settings;
  see [writing a project](docs/guide/writing-a-project.md#choose-which-modes-to-measure).
- Decode opt-in [DTMF digits](docs/features/analysis/dtmf.md) from FM audio and inspect their times and tone levels.
- Decode opt-in Open UV5R Mini 5RM and K5 text messages, and inspect AES TEXT headers. [Capture guide](docs/guide/text-capture.md)
- Measure LoRa frames, check CRCs and preview payloads. Read Meshtastic and MeshCore packet headers and supported
  public-channel contents and configured private or hashtag channels in the Inspector. [LoRa](docs/features/analysis/lora.md) · [Meshtastic](docs/features/analysis/meshtastic.md) · [MeshCore](docs/features/analysis/meshcore.md) · [Capture guide](docs/guide/lora-capture.md)
- See what you can use: the **Catalog** tab lists the built-in analysers (version, scope, options, every value with
  its unit), the test kinds and expression names, timeline blocks, action kinds, SDK helpers and the results-file
  format, read from the code of this build and filterable. See [catalog](docs/features/catalog/README.md).
- Click any plot or picture on an analyser, Eye or action card to open it larger in a modal: plots are redrawn at that
  size, pictures show at their own size with an **Open original** link, and the arrow keys step through the card's
  figures. On a phone, pinch and drag zoom and pan inside the modal.
- Compare two key-ups, from any runs, side by side on the same time, dB and deviation scales, with a **B - A**
  column for the numbers; zooming one side moves the other, and the address reopens the comparison.
- Copy a unique reference: a **Copy unique reference** button (**Copy reference** on a phone) on the Project view, the
  Results panel, a run's details, the Inspector and Compare puts a few plain lines on the clipboard (project, run,
  revision, key-up, their folders and API path, never the token) to paste into an AI agent. See
  [copy-reference](docs/features/copy-reference/README.md).
- Replace the bench sheet: a project's `results_table` groups the run's key-ups by tags (radio, rate, length, ...) into
  a table of sent, on air, decoded, what you typed and the worst verdict. Click a row to see its key-ups; a key-up a
  Redo set aside shows greyed with one-click Restore. See [results table](docs/features/timelines/results-table.md).
- Export a run: after each analysis the run's `export/` folder holds `results.json`, `keyups.csv`,
  `power_snr.csv` and `table.csv`, so an agent can read results without a browser. See
  [reading results without a browser](docs/guide/agents-reading-results.md).
- Work in projects: a folder with a versioned `project.json` (frequencies, dongle settings, tags, markers, decode
  profiles, and timelines, tests and actions that are stored and checked; timelines, checks and actions run, and its own analysers do too).
  `sdr-workbench validate <folder>` lists every problem with a fix, `sdr-workbench projects add <folder>` registers
  it, and the header's project chip picks from recently used projects. All projects lists every registered project, with status, runs and details. Runs start under it with its frequency and dongle
  settings and keep a snapshot of it. See [writing a project](docs/guide/writing-a-project.md).
- Look into a project: the **Project** tab shows its frequencies, tags and markers, analysers and tests with their
  rendered notes, decode profiles, timelines as step lists, actions (argv, and which environment names are set) and
  files. A line at the top of the Bench says whether the project was made for this workbench and which firmware it
  expects; the free-run card offers the project's frequencies. See [the Project view](docs/features/projects/project-view.md).
- Write a project's own analyser: `analysers/<name>.py` and a note, run on every key-up beside the built-ins in
  its own process with time, memory and file limits, and a small SDK that hands it the IQ, the demodulated audio
  and the built-ins' values. Its values, series, tables, images and verdict are checked, stored in the revision and
  marked stale when the file or `VERSION` changes; a crash in it never hides another result. `sdr-workbench selftest
  <folder>` runs every analyser's own test on synthetic IQ. See [writing an analyser](docs/guide/writing-an-analyser.md).
- Run a project's timeline: press **Start guided run** on the Bench's Ready card and walk its steps (prompts, timers, typed
  answers, tags, analyse) from any paired browser. Recording follows the timeline's window, each key-up carries the
  tags in force when it started, and Skip, Redo and Abort (with a reason) work from any browser without
  double-advancing. Timer and key-up steps can start and advance on their own, and a direct-mode DMR press counts as one key-up.
  The Bench becomes a run column: the tags in force, the current step large with its
  buttons (and a countdown for a timer), up next and a step rail with groups, with Enter, S and R as keys, and on a phone
  a dock with Stop and Next above the tab bar. The built-in Demo project has a short timeline to try. See [timelines](docs/features/timelines/README.md).
- Copy a radio's log from its own screen: a timeline `input` step with a `screen-log` field shows a panel instead of a
  text box. **Add photo…** takes a JPEG or PNG from disk (a phone's camera app, a screenshot); you drag and zoom it
  until the radio's LCD sits in the screen outline, and the photo joins a strip of thumbnails. A demo reader turns
  each photo into numbered rows you correct one by one (or drop and restore), a row read two ways has to be picked
  before **Submit**, and a computer with no reader set up lets you type the log as plain text. Edits from two
  browsers merge per row, and **Skip** or **Redo** on a step with photos asks first. On a phone the step's button is
  **Open camera**: a full-height capture sheet shows the live rear camera with the screen's outline drawn over it
  (zoom 2× to start, tap to focus), one big **Capture screen** button uploads each shot at once, and **Review** edits
  the rows screen by screen and **Submit log**. A phone with no live camera takes a photo with its camera app
  instead. Try it with the Demo project's "copy a radio's log from its screen" timeline. You can turn on an optional
  [Claude API reader](docs/features/screen-logs/readers.md) on the server (photos leave that machine only when you
  enable it). See [screen logs](docs/features/screen-logs/README.md) and
  [the phone capture sheet](docs/features/screen-logs/capture.md).
- Run a project's own commands from a timeline: a **check** (exit 0 is OK, otherwise red with its output and an
  **Override** that records who let it pass) or an **action** (an optional Go, the exact argv shown first, output
  streamed live, a clock with a tick for "press OK about 5 s in", the exit code, Stop). Commands come only from
  the project's allow-list, run as argv lists with no shell, one at a time, with secrets passed by environment
  variable name and hidden from the output. They may make other equipment transmit; the project that lists them is
  responsible. See [actions](docs/features/actions/README.md).
- Show a tool that cannot be a plug-in as a card: an action that writes a results file (a JSON file in the run folder)
  is read when it exits 0, checked against a documented schema and kept in the analysis revision. It shows as a card
  badged "action" (the command, exit code, checks, values, plots, pictures and files), a test can read its values
  (`rx_chain.corner_hz <= 300`), its own checks vote in the run verdict, and `sdr-workbench validate --results <file>`
  checks a file before the owner sees it. See [results actions](docs/features/actions/results-actions.md) and
  [the results file](docs/reference/results-file.md).
- Test what a run showed: a project's `tests` are one-line threshold tests (`levels.rms_dev_audio_hz >= 20`,
  parsed by a tiny expression language, never `eval`) and Python tests that can compare key-ups ("seq is the
  previous send's plus one, unless the radio was power-cycled"). Every key-up gets a verdict with its source
  ("fail: voice-has-audio: ...") in the list and the Inspector, the run gets a computed verdict you can override
  with a note (shown as "set by you"), errors are counted apart, and the verdicts reach the export and the Runs
  list. See [tests and verdicts](docs/features/tests-and-verdicts/README.md).
- Try the recorder without hardware with `sdr-workbench serve --demo`. The demo source writes synthetic I/Q
  at the selected sample rate. `--demo-scenario FILE` plays a repeatable scenario (noise, carriers, FM key-ups,
  capture playback) for profiling and screenshots. See [the test source](docs/guide/test-source.md).

## Hardware

- An RTL-SDR dongle (developed against an RTL-SDR Blog V4) and librtlsdr (the `rtl-sdr` package); `rtl_sdr` is used as a
  fallback.
- On an RTL-SDR Blog V4 with librtlsdr, try manual gain at 28 dB with digital AGC enabled, then watch the clip
  indicator as you adjust gain for your setup. The `rtl_sdr` fallback has no digital AGC control.
- A suitable attenuator / dummy load between the radio under test and the dongle. Do not key a handheld into the
  dongle's input directly.

## Licence

MIT: see [LICENSE](LICENSE). The bundled browser libraries in `web/vendor/` keep their own licences,
next to each file.
