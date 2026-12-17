# LoRa

The LoRa analyser reads the receive recording at its original sample rate and shifts the channel to baseband. It
reports spreading factor, bandwidth, coding rate, sync word, frequency offset, drift, SNR, time on air and payload
CRC. Each frame with a valid header gets a table row with its capture time. The first such frame supplies the
symbol shift plot, a packed chirp spectrogram and the scalar frame readings. The spectrogram spans the last four
preamble chirps, the sync word, the SFD and eight data symbols (about 16 symbols), clipped to the available IQ, with
12 time rows per symbol and 81 frequency columns across ±0.625 times the bandwidth. The table previews 16 payload bytes; the scalar preview holds 64 bytes.
Recognised sync words are hexadecimal text.

**Detect** requires a valid explicit header. A preamble with no valid header gives a skip reason that includes the
spreading factor and bandwidth. **Expect** records a result for every key-up and reports the best preamble readings
it found. Its `sync` is false when no header passes. **Off** leaves the key-up without a LoRa measurement.

Set `sf` to `auto` or an integer from 7 through 12. Set `bw_hz` to `auto`, `62500`, `125000`, `250000` or
`500000`. Automatic bandwidth search tries the frequency's supported bandwidth hint first, followed by 62.5, 125
and 250 kHz. The capture rate must be at least twice the bandwidth being searched.

The key-up detector misses frames shorter than 50 ms. Detection needs about +10 dB in the LoRa channel. The
analyser takes the first 20 s of a long key-up and includes up to 200 ms of context at either end, clipped at
recording boundaries and gaps. Carrier offset readings can be wrong near a quarter of the channel bandwidth.
A frame cut off after its header keeps its header measurements and has no CRC reading.

## Reading SNR

For a decoded frame the receiver fits each preamble chirp at its fractional frequency and measures
the remaining power in the LoRa bandwidth. This includes receiver distortion and quantisation noise.
An unconfirmed preamble can give a misleading reading. Leave quiet time around isolated packets so
the detector can measure the wideband background. Select 500 kHz explicitly if the project lacks that hint.
