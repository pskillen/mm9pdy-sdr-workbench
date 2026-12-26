# dPMR frames file

[`dpmr`](../features/analysis/dpmr.md) writes the undecoded AMBE+2 voice frames of a dPMR voice key-up into the
analysis revision.

| File | Content |
| --- | --- |
| `analysis/rev-N/dpmr/{n}.frames` | The frames, in time order. `n` is the key-up number. |
| `analysis/rev-N/dpmr/{n}.json` | A description of the frames file. |

For a joined key-up, the usual files describe the first confirmed over with voice. The analyser also writes each
over's frames and sidecar under `analysis/rev-N/dpmr/transmissions/kNN/over-NN/`, using the same `{n}.frames` and
`{n}.json` names inside each directory. The full key-up result lists these overs by ID.

**The workbench does not decode these frames itself.** It has no AMBE+2 decoder and applies no vocoder error
correction or de-interleave. When the owner names a decoder in the workbench config (`decoders.dpmr`, see
[Voice decoder](../guide/voice-decoder.md)), the workbench runs it on each eligible over's frames file and reads back
its WAV like M17 voice. Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

The record layout is the [DMR frames file](dmr-frames.md)'s: a flat run of **10-byte records**, one per 20 ms AMBE+2
frame, with no header. A decoder that reads a DMR voice frame's 72 on-air bits reads these unchanged.

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the frame was received. The 72 bits are **hard decisions** that may carry bit errors. `1`: an **erasure**, the payload is zero and a decoder should conceal it |
| 9 | The frame's 72 bits, most significant bit first |

Where the bits come from:

- A dPMR payload frame is 192 symbols (80 ms): 24 bits of frame sync (FS2) or colour code, the 72-bit control
  channel, then **four 72-bit vocoder frames** in on-air order (ETSI TS 102 490 clause 5.1). Each gives one record.
- The symbols are read through the standard receive filter, never the plain RRC comparison. Each bit pair comes from its symbol as `01` +3, `00` +1, `10` -1, `11` -3, the first bit of the pair first. dPMR
  scrambles its signalling blocks but not the voice, so nothing is descrambled, reordered, inverted or corrected: the
  AMBE+2 frame's own interleave and codes are still in place, as in a DMR frames file.
- A payload frame that was not found gives **four erasure records**. So does a frame that carries data in a
  "voice + appended data" call.
- The file covers every frame slot a payload frame was expected in: from the slot after the header to the slot
  before the end frame when they were read, so frames lost at the start or end of a call are erasures too. An edge
  that was not read starts or stops at the first or last frame found. Each record advances the audio by 20 ms.

A data call produces no frames file. A call whose version field is not 0 (not marked as standard content, which is
where a maker's scrambling or encryption sits) has its frames written but is held back from the decoder.

## `{n}.json`

```json
{
  "format": "dpmr-ambe72-v1",
  "frame_ms": 20,
  "frames": 96,
  "erasures": 0,
  "t0": 0.0958,
  "layout": "10-byte records, one per 20 ms vocoder frame: ...",
  "record_t0_s": [0.1158, 0.1358]
}
```

| Field | Meaning |
| --- | --- |
| `format` | `dpmr-ambe72-v1`. A change to the layout changes this string |
| `frame_ms` | 20 |
| `frames` | Records in the file, erasures included (the `dpmr_voice_frames` value) |
| `erasures` | Records with status `1` |
| `t0` | Seconds from the start of the analysed key-up to the first symbol of the first payload frame with voice. Its voice starts 48 symbols (20 ms) later |
| `layout` | The layout above in one line |
| `record_t0_s` | The time of each record in file order, in seconds from the analysed key-up start with the 20 ms offset included |

Analysis covers the first 10 s of a key-up by default, subject to the project cap. A key-up that is analysed again
keeps its files in the new revision when `dpmr` is not re-run.
