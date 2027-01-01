# Bench quick start

> The task-by-task [user guide](README.md) has a page and pictures for each job below. This page keeps the
> hardware set-up and the bench checks.

From a fresh checkout to "is the second key-up the same as the first?", on the bench with a handheld and an
RTL-SDR dongle. Every step names what you should see. The workbench only listens; it cannot key a radio.

## What you need

- An RTL-SDR dongle (developed against an RTL-SDR Blog V4) and librtlsdr (the `rtl-sdr` package).
- The radio under test, and an **attenuator or dummy load** between it and the dongle. Do not key a handheld into
  the dongle's input directly.
- A computer on your local network. A phone on the same Wi-Fi is optional but handy: it lets you watch the band
  while the radio is in your hand.

## HF (below 24 MHz)

HF needs an HF-capable dongle with a built-in upconverter; other dongles record noise. A capable dongle switches to HF automatically, with no workbench setting. HF reception on such a dongle is weaker than on a dedicated HF receiver. For SSB, enter the suppressed-carrier dial frequency.

## Before the first recording

- Plug the dongle in directly (a short USB extension is fine) and check no other program has it open: close SDR
  software, `rtl_tcp` and `rtl_sdr`. If the Run card says **Dongle busy**, close them and unplug and re-plug the dongle.
- On Linux the kernel's DVB driver can grab the dongle before the workbench does. If the dongle is never found,
  blacklist `dvb_usb_rtl28xxu` (see the `rtl-sdr` package notes) and re-plug it. If you get a permission error, add a
  udev rule for the dongle (the `rtl-sdr` package ships one) or run from a login that may use USB devices.
- Settings live in `~/.config/sdr-workbench/config.json` (the data folder is `~/.local/share/sdr-workbench`).
  Use `--config` and `--data` to point somewhere else.

## 1. Set up

```bash
uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e .
source .venv/bin/activate
```

Try it without hardware first: `sdr-workbench serve --demo` plays a synthetic voice burst and a data burst. Stop it
with Ctrl+C when you have seen the page (it prints "Workbench stopped." and exits, after stopping any recording).

For the real thing start the server (use your computer's LAN address if you want the phone):

```bash
sdr-workbench serve --lan 192.168.1.20
```

Use the pairing link it prints, or `sdr-workbench open` on the same computer. The header reads **Connected: this
browser**. Nothing else is listening: every browser needs the pairing token.

## 2. Pair the phone

Choose **Pair phone** in the desktop header (or run `sdr-workbench pair`) and scan the code with the phone's camera.
The phone opens the same workbench and keeps a cookie, so the token leaves the address bar. **Forget all devices**
in the header's menu signs every browser out and needs a new link.

## 3. Record

1. In **Run**, enter the frequency, for example `433.4M`. Leave gain on **Auto** for a first look; if the band says
   **CLIP**, lower the gain by hand and try again. Add a label such as `UV-5R voice, squelch 3` so the run is easy
   to find later.
2. Choose **Start**. The band shows **LISTENING** and the capture clock.
3. Key the radio. The band shows **ON AIR** while the transmission lasts and the **Key-ups this run** list grows.
   Press a numbered marker (or **1** to **9** on the desktop) to stamp what you just did.
4. Choose **Stop**. The workbench analyses the run and a line at the top of the Bench says **Results updated**.

If the band turns red and says **NOT RECORDING**, the Run card says why (for example another program has the
dongle open).

## Running a timeline

A project can carry a timeline: a script of steps for a bench session. Switch to the project: the Bench shows its
guided run with every step listed. Press **Start guided run** (**Free run instead** is for a plain recording). The Bench then shows the current step large at the top left, with
what to do under it, and everything you press is on screen without scrolling.

1. Read the step. A **prompt** wants you to do something, such as key up; **Next** when done (press **Enter**). A
   prompt may move on by itself a moment after its key-ups ("Moving on in 1.6 s"); **Hold** keeps it.
2. A **timer** has **Start**, a countdown and a bar (or counts down by itself when the timeline says so). **Next**
   stays grey until it reaches zero.
3. An **input** asks what you saw: tap the answer (or its letter), fill the rest and **Submit**. The line "For
   key-up #38" says which key-up the answer belongs to; **Change key-up…** picks another.
   If the answer is a radio's log read off its screen, the input is a **screen-log panel**: **Add photo…**, move and
   zoom the photo until the radio's LCD sits in the box, **Add**, then correct the rows it reads and **Submit**. See
   [screen logs](../features/screen-logs/README.md).
4. **Skip** (**S**) leaves a step out; **Redo** (**R**) does it again and the first attempt's key-ups are set aside.
   **Abort…** stops the run and asks why.
5. Under the step, **Up next** shows the next three steps and **All steps** the whole script, with groups folded.

On a phone the **Steps** tab shows the same card with **Stop** and the main button docked above the tab bar, so one
thumb can run the whole timeline. See [the run column](../features/timelines/bench.md) for every part and key.

## 4. Read the results

Choose **Show** on the line at the top. **Results** lists one row per key-up: time, length, level, SNR, offset, peak and RMS
deviation, the decode and flags.

- **silent** (red): a carrier with no audio. A transmitter that keys up and sends nothing, such as a dead
  microphone.
- **clipped**: the receiver saturated. Lower the gain and record again.
- **after gap** / **near gap**: samples went missing next to this key-up. Treat its edges with care.
- **Decode**: "FSK 1200 · CRC ok · seq 3" when a data frame decoded, "no sync" otherwise (voice always says "no
  sync"). **inferred** means the frame format has not been checked against a real capture yet.

Click a row to open the **Inspector**: the numbers, the RF and audio spectrograms, deviation, SNR and clipping on one
time axis, and **Play** for the audio. Ctrl+wheel to zoom, drag to pan, double-click to go back.

## 5. Compare two key-ups

1. Open the first key-up in the Inspector and choose **Compare with...**. It becomes **A**. On a phone: **Results**
   tab, tap a key-up, then **Compare...** in the header (the word "with" is hidden to save room); A sits above B, and
   the Compare view has no bottom tab yet.
2. In **B**, choose a run and a key-up. The run can be the same one or any other in the library.
3. Both sides now use the same time span, the same dB range and the same deviation range, and the **Numbers** table
   shows A, B and **B - A**. Scrolling or dragging on one side moves the other.
4. **Swap A ↔ B** exchanges them. The address (`#/compare?...`) can be bookmarked or sent to someone on your
   network.

## 6. Find, annotate and clean up runs

**Runs** lists the selected project's runs (**All projects** shows every project's) with their title, length,
key-ups and size, and a gauge for the disk cap. Search by label, notes or frequency; click a run's title to open it in
Results and the Inspector under a header that names it ("Viewing run ..., not live"; amber, with **Switch to ...**,
when it is from another project); **Re-analyse** runs the analysis again. The row's **⋯** holds **Rename…**,
**Notes and files** (the notes and the downloads), **Copy unique reference** and **Delete…**, which asks first. The
**⋯** in the bar holds **Clear this project's runs…** (**Clear all…** on All projects), which needs you to type
`delete all`. A run that is still recording cannot be deleted.

## 7. Export

The **Export** menu above the key-up list, and **Notes and files** in Runs, download `results.json`,
`keyups.csv`, `power_snr.csv` and the IQ capture. The same three results files are written to the run's `export/`
folder after every analysis (`~/.local/share/sdr-workbench/runs/default/<run id>/export/`), where a script or an
agent can read them without the browser: see [reading results without a browser](agents-reading-results.md).

## Bench check for a dead microphone

Record a voice key-up, then a "menu, EXIT, PTT" key-up (open the menu, press EXIT, then PTT with nothing said) in the
same run or two runs. Expect the second to be marked **silent**, its deviation trace sitting inside the shaded
**dead carrier** band, and the Compare table to show a large negative **RMS deviation** difference with similar
level and SNR. Export `keyups.csv` and check the same two rows there.

## More bench checks

- **Gapless.** Record for 10 minutes or more with the computer otherwise busy and read **Gapless** in the band. If it
  lists missing samples, note how much and when; key-ups next to a gap are marked **after gap** / **near gap**.
- **Clipping.** Raise the gain by hand until **CLIP** shows in the band, then check that the key-up in Results says
  `clipped` with a percentage and the Inspector's Clip lane shows bars. Lower the gain and the flag goes away.
- **Dongle access.** Unplug the dongle and press **Start**: expect a plain not-found or **Dongle busy** message, not a
  crash. Plug it back in and use **Try again**.
- **Phone.** Watch **ON AIR** appear while you key the radio and press a numbered marker on the phone; the marker shows
  on the key-up list.

- **4FSK, M17 or DMR.** To check an M17 or DMR transmitter's eye, levels and decode, see [checking a 4FSK, M17 or DMR
  transmitter](m17-eye.md).

## If something looks wrong

| You see | Try |
| --- | --- |
| **NOT RECORDING** | Read the Run card; **Try again** keeps your settings |
| **CLIP** or `clipped` | Lower the gain or add attenuation |
| **after gap** / the band lists missing samples | The computer or the dongle dropped samples; close other heavy programs |
| Results do not change after Re-analyse | Press **Show** on the line at the top: the screen only changes when you ask |
| The Bench is empty after a reload or a project switch | By design: it shows a run only while it records and until **New run** or a switch. **Open results** in "Last run here" opens the last one |
| "These results were replaced by a newer analysis" | The server keeps the two newest analyses of a run; press **Show** |
| Recording refuses to start: disk cap | Delete old runs in **Runs**, or raise `disk_cap_bytes` in `~/.config/sdr-workbench/config.json` |
