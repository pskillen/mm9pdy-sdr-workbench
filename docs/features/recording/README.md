# Recording

**Status:** In progress

A free run captures one stream of unsigned I/Q samples into its own folder under
`runs/<project>/` (`runs/default/` unless a [project](../projects/README.md) is current, whose frequency and dongle
settings the form starts with, and which the run snapshots). There is one shared recorder. Start a run on **Bench** or **Steps**,
and use **Stop** on the recorder strip (the head of the Live column; one slim line on the other views; a small
banner on a phone) to end it. The strip shows **REC** and switches between **LISTENING** and **ON AIR** during
capture, and names a guided run and its step ("Mic gain A/B · step 2 of 7"). After a clean stop it returns to **IDLE**.

While a free run records, a **Free run** card takes the place of the form: "Key up when you are ready", the newest
key-up heard and the settings in force. After the stop the card says **Run stopped** and, like an ended guided run's
card, offers **Show results** once the analysis is ready (the primary button reads **Analysing** meanwhile). The Run
form stays below it, so a second run is one press.

- [Recorder process](recorder.md) covers the sources, counters and lifecycle.
- [Run folder](../../reference/run-folder.md) lists the files and fields.
- [Live view](../live-view/README.md) covers the plots, on-air detector, key-up strip and markers.
- [Browser guide](../../guide/browser.md#record-a-free-run) covers the controls.

## Sources and settings

| Source | How it records |
| --- | --- |
| `librtlsdr` | Uses the library's asynchronous reads. Supports the RTL2832 digital AGC as a separate setting from tuner gain. |
| `rtl_sdr` | Pipes I/Q samples through the same counters. Used when configured or when the library cannot load. Digital AGC is unavailable. |
| `demo` | Generates synthetic I/Q in real time or loops a supplied `--demo-iq` file. The dongle stays closed. |

The default sample rate is 240 kS/s. The form also offers 1.024 MS/s and preserves a supported rate from the
config. The default tuning offset puts the dongle 50 kHz below the channel. **Auto** and **0 dB** both select
automatic tuner gain. Auto clipped 21–27% of I/Q bytes in the profiling captures. The state band shows **CLIP**
when the last counter window exceeds 1%. A gap is flagged when the cumulative sample shortfall since the first
buffer, after accounting for previous gaps, exceeds one 32 KiB USB buffer (16,384 I/Q pairs). The band shows
the total time missing, the number of gaps and the time of the latest gap on the capture clock.

The disk cap defaults to 10 GiB across all projects. The recorder stops at the earliest of Stop, the requested
maximum length, the disk cap and the space available on the project's runs filesystem when the run starts, with 2 MB reserved
for overhead. Use the estimate next to **Sample rate** to see how many minutes fit at that rate.

## HF (below 24 MHz)

HF needs an HF-capable dongle with a built-in upconverter; other dongles record noise. A capable dongle switches to HF automatically, with no workbench setting. HF reception on such a dongle is weaker than on a dedicated HF receiver. For SSB, enter the suppressed-carrier dial frequency.

## Recording errors

The band shows **NOT RECORDING**, and the Run card explains the error. The Dongle panel shows the source and
settings available to the browser. **Try again** starts another run with the current form settings.

| Message | What to try |
| --- | --- |
| Dongle busy | Close other SDR programs or stop `rtl_tcp` or `rtl_sdr`. Reconnect the dongle if it is still busy. |
| Dongle missing | Check the USB connection and reconnect the dongle. |
| Recording disk cap reached, not enough free space, or disk full | Make space on the recording disk or adjust `disk_cap_bytes` if the cap is the limit. |
| The recorder stopped unexpectedly | Check the USB connection and the run's `rtl.log`, then try again. Captured samples are kept. |
| Could not save the recording status | Check the recording disk and try again. The workbench saves the previous run's status before starting another run. |

Failures before the first sample leave the library without a new run folder, and without an empty `runs/<project>/`
folder when it would have held only that run. A free start waits for the recorder's first buffer, like a timeline
start waits to be armed, so a start the dongle refuses (busy, missing) answers `409` with the same plain message as
a busy start already did (`POST /api/runs` returns `{"error": ...}`); the page shows it on the Run card as before.

## Known gaps

Timelines are pending (analysis of a stopped run is described in [analysis](../analysis/README.md)). The error card cannot
identify which program holds the dongle.
