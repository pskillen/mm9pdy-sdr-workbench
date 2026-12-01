# P25 frames file

For each P25 key-up that has voice frames (LDU1 or LDU2), the P25 analyser writes the key-up's IMBE voice frames,
**undecoded**, into the analysis revision. **The analyser is not in the workbench yet**: this page fixes the format so
that a decoder can be written and tested against it first.

| File | Content |
| --- | --- |
| `analysis/rev-N/p25/{n}.frames` | The frames, in time order. `n` is the key-up number; the path from the run folder is `analysis/rev-N/p25/{n}.frames`. |
| `analysis/rev-N/p25/{n}.json` | A description of the frames file. |

**The workbench does not decode these frames itself.** It has no IMBE decoder and applies no vocoder error correction,
de-interleave or de-whitening. The files exist for a decoder the owner supplies. When the owner names one in the
workbench config (`decoders.p25`, see [Voice decoder](../guide/voice-decoder.md)), the workbench runs it on each
key-up's `{n}.frames` and reads back its WAV like M17 voice; with none set, the voice line stays "Voice not decoded".
Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

A flat run of **19-byte records**, one per 20 ms IMBE frame, with no header:

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the voice frame (LDU) was found. The 144 bits are **hard decisions** that may carry bit errors. `1`: an **erasure**, the LDU was not found and the payload is zero, so a decoder should conceal it |
| 18 | The frame's 144 bits, most significant bit first |

Each LDU gives nine records, in the order the LDU carries its nine IMBE frames. The bits are the frame's 144 bits as
they are on air with the status symbols removed (TIA-102.BAAA: `01` is +3, `00` is +1, `10` is -1, `11` is -3, the
first bit of the dibit first). No bit is reordered or corrected: the IMBE frame's own interleave, its Golay and Hamming
codes and its pseudo-random mask (TIA-102.BABA) are all still in place.

An LDU missing between two found ones is nine erasure records, so the file's time is `t0 + 20 ms x record index`. LDUs
before the first found one are not filled. An **encrypted** call's frames are written too, as cipher text, and the
decoder is not run on them.

## `{n}.json`

```json
{
  "format": "p25-imbe144-v1",
  "frame_ms": 20,
  "frames": 36,
  "erasures": 0,
  "t0": 0.0841,
  "layout": "19-byte records, one per 20 ms IMBE frame: ..."
}
```

| Field | Meaning |
| --- | --- |
| `format` | `p25-imbe144-v1`. A change to the layout changes this string |
| `frame_ms` | 20 |
| `frames` | Records in the file, erasures included |
| `erasures` | Records with status `1` |
| `t0` | Seconds from the start of the analysed key-up to the frame sync of the first LDU found. That LDU's first IMBE frame starts 11.875 ms later, after the frame sync and the NID (57 symbols at 4800 baud) |
| `layout` | The layout above in one line |

The key-up is read from the first 10 s only. A key-up that is analysed again keeps its files in the new revision when
the P25 analyser is not re-run.
