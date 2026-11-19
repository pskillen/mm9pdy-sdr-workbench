# MM9PDY SDR Workbench

A receive-only RF test bench for checking what a radio actually puts on the air. A cheap SDR dongle (RTL-SDR)
records a channel while you key a radio; the workbench finds each transmission and measures it: level, SNR,
frequency error, deviation, spectrum, and demodulated audio you can play. Where a transmission carries data, it
tries to decode it.

It grew out of firmware-modification work on handheld amateur radios, where juggling several terminals and Python
scripts while keying a radio was impractical. The aim is a bench tool that stands on its own and serves any
narrowband analogue or simple-digital transmitter test: does it transmit, is it on frequency, is the deviation right,
does the audio come through, does the data burst decode, and is the second key-up the same as the first.

> **Status:** early. The CLI and authenticated browser shell are available. The recorder is planned.

## Principles

- **Receive only.** The workbench only listens: it records from an RTL-SDR dongle, which cannot transmit, and has no
  way to key a radio itself. A project can give it a list of commands to run during a test, for example to send
  traffic through a hotspot; those commands may make other equipment transmit, and the project that lists them is
  responsible for what they do.
- **Your machine, your LAN.** The workbench runs on your computer and can serve your phone on the local network.
  Every device needs a pairing token, including the computer running the server. Access stays on your local
  network, with no accounts or cloud service.
- **One capture at a time.** The dongle is a single shared device.
- **Results stay put.** Live updates never disturb a clip you are playing or a section you have open.

## Quick start

```bash
uv venv --python 3.14 .venv && uv pip install --python .venv/bin/python -e .
source .venv/bin/activate
sdr-workbench serve
```

Open the pairing link printed by the server, or run `sdr-workbench open` from another terminal.

For phone pairing, start the server with `sdr-workbench serve --lan <address>`, using your computer's LAN IP address.
Choose **Pair phone** in the browser header, or run `sdr-workbench pair` in a second terminal.
See the [browser guide](docs/guide/browser.md) for pairing and device controls.

## Planned features

- Channel set-up with presets (frequency, bandwidth, gain, PPM, markers).
- Live view while recording: level/SNR meter, RF waterfall, an "on air" indicator, one-key markers.
- Per-transmission results: timing, level, SNR, offset, peak and RMS deviation, stacked RF and audio spectrograms,
  playable audio.
- Configurable data-burst decoding (2-FSK frame profiles).
- Side-by-side comparison of two transmissions.
- A capture library: label, notes, search, re-analyse, export, delete.

## Hardware

- An RTL-SDR dongle (developed against an RTL-SDR Blog V4) and librtlsdr (the `rtl-sdr` package); `rtl_sdr` is used as a
  fallback.
- A suitable attenuator / dummy load between the radio under test and the dongle. Do not key a handheld into the
  dongle's input directly.

## Licence

TBD.
