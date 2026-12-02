# NXDN frames file

For each NXDN48 key-up that has voice frames, [`nxdn`](../features/analysis/nxdn.md) writes the key-up's AMBE+2 voice
frames, **undecoded**, into the analysis revision. NXDN96 key-ups get no file: their voice is not handled.

| File | Content |
| --- | --- |
| `analysis/rev-N/nxdn/{n}.frames` | The frames, in time order. `n` is the key-up number; the path from the run folder is `analysis/rev-N/nxdn/{n}.frames`. |
| `analysis/rev-N/nxdn/{n}.json` | A description of the frames file. |

**The workbench does not decode these frames itself.** It has no AMBE+2 decoder and applies no vocoder error
correction or de-interleave. When the owner names a decoder in the workbench config (`decoders.nxdn`, see
[Voice decoder](../guide/voice-decoder.md)), the workbench runs it on each key-up's `{n}.frames` and reads back its WAV
like M17 voice. Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

The record layout is the [DMR frames file](dmr-frames.md)'s: a flat run of **10-byte records**, one per 20 ms AMBE+2
frame, with no header. A decoder that reads a DMR voice frame's 72 on-air bits reads these unchanged.

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the frame was received. The 72 bits are **hard decisions** that may carry bit errors. `1`: an **erasure**, the payload is zero and a decoder should conceal it |
| 9 | The frame's 72 bits, most significant bit first |

What differs from DMR is where the bits come from:

- An NXDN frame is 192 symbols (80 ms at NXDN48): the frame sync word (10 symbols), the LICH, the SACCH and two halves
  of 144 bits. A half that carries voice holds two 72-bit AMBE+2 frames, one after the other. Each frame of the key-up
  gives **four records**: the first half's two voice frames, then the second half's.
- The bits are **descrambled**. On air every symbol after the frame sync word is scrambled: a 9-bit sequence
  (x^9 + x^4 + 1, register `0E4` hex at the start of each frame, least significant bit out first) gives one bit per
  symbol, and a 1 inverts the symbol's sign, which is the first bit of its dibit. The file holds the bits with that
  undone, each from its symbol as `01` +3, `00` +1, `10` -1, `11` -3, the first bit of the dibit first. Nothing else is
  reordered, inverted or corrected: the AMBE+2 frame's own interleave and codes are still in place, as in a DMR frames
  file.
- A half that carried signalling instead of voice (a FACCH1, the LICH says which) is **two erasure records**. A frame
  missing from the frame grid between the first and last voice frame is **four**. So the file's time is
  `t0 + 20 ms x record index`. Frames before the first voice frame and after the last are not filled.

A call whose VCALL names a cipher has its frames written too, as cipher text, and the decoder is not run on them; a
call whose VCALL was not heard (so its cipher was not read) is decoded.
NXDN96 key-ups get no file.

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
| `t0` | Seconds from the start of the analysed key-up to the frame sync word of the first frame with voice. Its first voice frame starts 20 ms later, after the sync word, LICH and SACCH (48 symbols) |
| `rate` | 48 |
| `layout` | The layout above in one line |

The key-up is read from the first 10 s only. A key-up that is analysed again keeps its files in the new revision when
`nxdn` is not re-run.
