# LoRa analyser

**Status:** In progress: decodes real Meshtastic LongFast and MeshCore UK captures; the Inspector view is tested on synthetic signals, and a check on the live bench is pending.

The built-in `lora` analyser reads the original-rate IQ for one channel and reports frames with a valid explicit header. Detect requires a valid header; Expect always returns measurements and marks `sync: false` when none is found; Off skips LoRa. Set the mode and optional spreading factor and bandwidth in the [project format](../../reference/project-format.md).

The Inspector's LoRa card holds a row per frame, and starts open when LoRa is the key-up's decode (no Meshtastic or MeshCore packet): capture time, sync word, spreading factor, bandwidth, coding rate, length, header and payload CRC checks, carrier offset, SNR and payload preview. The first frame supplies the scalar values, symbol plot and chirp spectrogram covering the last four preamble chirps, the sync word, the SFD and eight data symbols, across ±0.625 times the channel bandwidth. Values also include preamble length, drift, low data rate optimisation, time on air and frame and CRC counts. The table previews 16 payload bytes; the scalar value previews 64 bytes. Meshtastic's sync word reads `0x2B`. A frame cut off after its header has a null CRC and a note; it is not counted as a CRC failure.

The revision's `lora.json` contains light results and skip reasons; `lora/kNN.json` holds the complete result. See [capturing LoRa](../../guide/lora-capture.md) for settings.

The **Packets** lane uses each row's `t_s` (preamble start on the capture clock) and `airtime_ms` (that frame's
time on air in milliseconds). Older results without airtime show a marker at the preamble. **Power** comes from
the revision detector's `channel_power` series. The shared **RF** lane shows roughly −12.5 to +9.9 kHz around
the marked frequency. The LoRa card's chirp plot shows a wider frequency span.

## Known gaps

- Detection needs about +10 dB SNR in the LoRa channel; the key-up detector can miss short narrow bursts at its default 10 dB threshold. Two real MeshCore fixtures needed 6 dB.
- Frames shorter than 50 ms can be missed. Only one channel is analysed per run and a key-up is cut at 20 s. The live waterfall shows only ±25 kHz.
- With automatic bandwidth on a 250 kHz frequency, narrower fallback searches can decode a MeshCore frame within a Meshtastic channel. Set the bandwidth explicitly to restrict the search.
- Carrier offset readings can be wrong near a quarter of the channel bandwidth. A real-radio check is pending.
- No real Meshtastic recording is committed, because the frames seen so far come from other people's nodes. The SX126x sync word (0x2B), SF11, 250 kHz, CR 4/5 and LDRO were checked only against local captures; committed tests cover them with synthetic frames.
- When no frame has a valid header, the skip reason and the Expect values name the strongest preamble across every spreading factor and bandwidth tried, which can differ from the real settings.

## Reading SNR

For a decoded frame the receiver fits each preamble chirp at its fractional frequency and measures
the remaining power in the LoRa bandwidth. This includes receiver distortion and quantisation noise.
An unconfirmed preamble can give a misleading reading. Leave quiet time around isolated packets so
the detector can measure the wideband background. Select 500 kHz explicitly if the project lacks that hint.
