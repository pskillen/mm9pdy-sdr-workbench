# DMR frames file

For each DMR key-up that has voice bursts, [`fsk4`](../features/analysis/fsk4.md) writes the key-up's AMBE+2 voice
frames, **undecoded**, into the analysis revision:

| File | Content |
| --- | --- |
| `analysis/rev-N/dmr/{n}.frames` | The frames, in time order. `n` is the key-up number. |
| `analysis/rev-N/dmr/{n}.json` | A description of the frames file. |

**The workbench does not decode these frames.** It has no AMBE+2 decoder and applies no vocoder error correction or
de-interleave; the voice line on the Eye card stays "Voice not decoded". The files exist for a decoder the owner
supplies, and the revision folder is where it finds them. Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

A flat run of **10-byte records**, one per 20 ms AMBE+2 frame, with no header:

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the frame was received. `1`: an **erasure**, the burst was missing or unusable and the payload is zero, so a decoder should conceal it |
| 9 | The frame's 72 bits, most significant bit first |

Each voice burst gives three frames. A burst carries 216 vocoder bits (ETSI TS 102 361-1 6.1: the first 108 bits of the
burst, then the last 108 bits, around the 48-bit SYNC or EMB field in the middle). They are cut, in the order the
burst places them, into frames of bits 0-71, 72-143 and 144-215 of that 216-bit run. No bit is reordered, inverted or
corrected.

Bursts are written in superframe order, A to F (a superframe is six bursts, 360 ms), so three records are 60 ms of
voice and the file's time is `t0 + 20 ms x record index`. A burst of a superframe that was not decoded is three
erasure records, in its place. A whole superframe missing between two found ones (its voice SYNC was not found) is 18
erasure records, so the time stays right. Bursts missing before the first superframe or after the last are not
filled.

## `{n}.json`

```json
{
  "format": "dmr-ambe72-v1",
  "frame_ms": 20,
  "frames": 144,
  "erasures": 0,
  "t0": 0.0607,
  "slot": null,
  "layout": "10-byte records, one per 20 ms AMBE+2 frame: ..."
}
```

| Field | Meaning |
| --- | --- |
| `format` | `dmr-ambe72-v1`. A change to the layout changes this string |
| `frame_ms` | 20 |
| `frames` | Records in the file, erasures included (the `dmr_voice_frames` value) |
| `erasures` | Records with status `1` |
| `t0` | Seconds from the start of the analysed key-up to the first frame |
| `slot` | `1` or `2` when the SYNC says TDMA direct slot 1 or 2; `null` for MS or BS sourced SYNCs, which do not name a slot |
| `layout` | The layout above in one line |

A key-up that is analysed again keeps its files in the new revision when `fsk4` is not re-run. The key-up is read from
the first 10 s only, as the rest of `fsk4` is.
