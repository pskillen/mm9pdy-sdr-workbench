# Capture LoRa

Create a project as described in [writing a project](writing-a-project.md), and add a frequency for the signal you want to inspect. For Meshtastic LongFast use 869.525 MHz (`hz: 869525000`) and `bandwidth_hz: 250000`. Set `dongle.sample_rate` to `1024000` and `dongle.offset_hz` to `250000`. For MeshCore UK narrow use 869.618 MHz (`hz: 869618000`) and `bandwidth_hz: 62500`; the default 240 kS/s sample rate is enough on its own. One project with both frequencies and the 1.024 MS/s sample rate and 250 kHz offset works for both.

Set `analysers.lora.mode` to `detect` to show decoded frames, `expect` to also see diagnostics without frame sync, or `off` to skip LoRa. See the [project format](../reference/project-format.md) for options. Auto bandwidth can search narrower channels: a MeshCore frame inside the LongFast channel can appear on a Meshtastic run. Set `options.bw_hz` explicitly to restrict the search.

Record short runs: 1.024 MS/s uses about 7.4 GB an hour against the default 10 GiB disk cap. A 60-second run at that rate analysed in about 17 seconds on a desktop PC during development; expect it to vary with the machine. Open the results and select a key-up. The Decode cell identifies LoRa; open the LoRa card for the frame table, CRC, signal measurements, symbol plot and hexadecimal payload preview. A cut-off frame has no CRC result. The live waterfall shows only ±25 kHz even when the recording covers more.

If bursts are missed, the key-up detector's default 10 dB threshold may be too high: two real MeshCore fixtures needed 6 dB. Frames under 50 ms can be missed. See [LoRa analysis](../features/analysis/lora.md) for limits.
