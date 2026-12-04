# NXDN frames file

[`nxdn`](../features/analysis/nxdn.md) writes undecoded AMBE+2 voice frames from NXDN48 and half-rate NXDN96
key-ups into the analysis revision. NXDN96 half-rate voice is identified by voice option 2 in the call message.

| File | Content |
| --- | --- |
| `analysis/rev-N/nxdn/{n}.frames` | The frames, in time order. `n` is the key-up number; the path from the run folder is `analysis/rev-N/nxdn/{n}.frames`. |
| `analysis/rev-N/nxdn/{n}.json` | A description of the frames file. |

For a joined key-up, the usual files describe the first confirmed over with voice. The analyser also writes each
over's extractable frames and sidecar under `analysis/rev-N/nxdn/transmissions/kNN/over-NN/`, using the same
`{n}.frames` and `{n}.json` names inside each directory. The full key-up result lists these overs by ID.

**The workbench does not decode these frames itself.** It has no AMBE+2 decoder and applies no vocoder error
correction or de-interleave. When the owner names a decoder in the workbench config (`decoders.nxdn`, see
[Voice decoder](../guide/voice-decoder.md)), the workbench runs it on each eligible over's frames file and reads back its WAV
like M17 voice. Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

The record layout is the [DMR frames file](dmr-frames.md)'s: a flat run of **10-byte records**, one per 20 ms AMBE+2
frame, with no header. A decoder that reads a DMR voice frame's 72 on-air bits reads these unchanged.

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the frame was received. The 72 bits are **hard decisions** that may carry bit errors. `1`: an **erasure**, the payload is zero and a decoder should conceal it |
| 9 | The frame's 72 bits, most significant bit first |

What differs from DMR is where the bits come from:

- An NXDN RF frame is 192 symbols (80 ms at NXDN48 or 40 ms at NXDN96). It contains the frame sync word
  (10 symbols), the LICH, the SACCH and two 144-bit halves. Each half carrying AMBE+2 voice holds two 72-bit
  records, in on-air order.
- The bits are **descrambled**. On air every symbol after the frame sync word is scrambled: a 9-bit sequence
  (x^9 + x^4 + 1, register `0E4` hex at the start of each frame, least significant bit out first) gives one bit per
  symbol, and a 1 inverts the symbol's sign, which is the first bit of its dibit. The file holds the bits with that
  undone, each from its symbol as `01` +3, `00` +1, `10` -1, `11` -3, the first bit of the dibit first. Nothing else is
  reordered, inverted or corrected: the AMBE+2 frame's own interleave and codes are still in place, as in a DMR frames
  file.
- At NXDN48, a half carrying FACCH1 signalling gives **two erasure records**. A missing RF frame gives **four**.
- At half-rate NXDN96, each voice RF frame (LICH option 3) carries four 20 ms records and alternates with a
  FACCH1 RF frame (LICH option 0). FACCH1 takes no audio time. A missing voice RF frame gives **four erasure
  records**, and a missing FACCH1 frame contributes zero records.
- Erasures are inserted between the first and last voice RF frames. Each record advances the audio by 20 ms.

A call whose VCALL names a cipher has its frames written as cipher text and is held back from the decoder.
Extractable voice from a call with an unread cipher can still be decoded. Full-rate NXDN96 produces no frames file.

## `{n}.json`

```json
{
  "format": "nxdn-ambe72-v1",
  "frame_ms": 20,
  "frames": 32,
  "erasures": 0,
  "t0": 0.0875,
  "rate": 48,
  "layout": "10-byte records, one per 20 ms AMBE+2 frame: ..."
}
```

| Field | Meaning |
| --- | --- |
| `format` | `nxdn-ambe72-v1`. A change to the layout changes this string |
| `frame_ms` | 20 |
| `frames` | Records in the file, erasures included (the `nxdn_voice_frames` value) |
| `erasures` | Records with status `1` |
| `t0` | Seconds from the start of the analysed key-up to the sync word of the first RF frame with voice. Its payload starts 48 symbols later (20 ms at NXDN48, 10 ms at NXDN96) |
| `rate` | 48 or 96 |
| `layout` | The layout above in one line |
| `record_t0_s` | Optional array of voice record times in file order, in seconds from the analysed key-up start with the payload offset included |

Analysis covers the first 10 s of a key-up by default, subject to the project cap. A key-up that is analysed again keeps its files in the new revision when
`nxdn` is not re-run.
