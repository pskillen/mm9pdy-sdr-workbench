# MM9PDY SDR Workbench

A receive-only RF test bench for checking what a radio actually puts on the air. A cheap SDR dongle (RTL-SDR)
records a channel while you key a radio; the workbench finds each transmission and measures it: level, SNR,
frequency error, deviation, spectrum, and demodulated audio you can play. Where a transmission carries data, it
tries to decode it.

It grew out of firmware-modification work on handheld amateur radios, where juggling several terminals and Python
scripts while keying a radio was impractical. The aim is a bench tool that stands on its own and serves any
narrowband analogue or simple-digital transmitter test: does it transmit, is it on frequency, is the deviation right,
does the audio come through, does the data burst decode, and is the second key-up the same as the first.

> **Status:** early. Design in progress; no code yet.

## Principles

- **Receive only.** Nothing in the workbench transmits or can be made to.
- **Your machine, your LAN.** Served from your own computer, reachable from your phone on the local network. Never
  exposed to the internet; no accounts, no cloud.
- **One capture at a time.** The dongle is a single shared device.
- **Results stay put.** Live updates never disturb a clip you are playing or a section you have open.

## Planned features

- Channel set-up with presets (frequency, bandwidth, gain, PPM, markers).
- Live view while recording: level/SNR meter, RF waterfall, an "on air" indicator, one-key markers.
- Per-transmission results: timing, level, SNR, offset, peak and RMS deviation, stacked RF and audio spectrograms,
  playable audio.
- Configurable data-burst decoding (2-FSK frame profiles).
- Side-by-side comparison of two transmissions.
- A capture library: label, notes, search, re-analyse, export, delete.
- Works in a desktop browser and on a phone.

## Hardware

- An RTL-SDR dongle (developed against an RTL-SDR Blog V4) and `rtl_sdr` on the path.
- A suitable attenuator / dummy load between the radio under test and the dongle. Do not key a handheld into the
  dongle's input directly.

## Licence

TBD.
