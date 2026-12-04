# DMR frames file

For each DMR key-up that has separable voice bursts, [`dmr`](../features/analysis/dmr.md) writes AMBE+2 voice
frames into the analysis revision. The standard files describe the primary over:

| File | Content |
| --- | --- |
| `analysis/rev-N/dmr/{n}.frames` | The frames, in time order. `n` is the key-up number; the path from the run folder is `analysis/rev-N/dmr/{n}.frames`. |
| `analysis/rev-N/dmr/{n}.json` | A description of the frames file. |
| `analysis/rev-N/dmr/transmissions/kNN/over-NN/{n}.frames` and `{n}.json` | Separate frame files and descriptions for extractable overs in a joined span. `over-NN` is the ID in `voice_map`. |

**The workbench does not decode these frames itself.** It has no AMBE+2 decoder and applies no vocoder error correction
or de-interleave. The files exist for a decoder the owner supplies. When the owner names one in the workbench config
(`decoders.dmr`, see [Voice decoder](../guide/voice-decoder.md)), the workbench runs it on each over's `{n}.frames`
and reads back its WAV like M17 voice; with none set, the voice line on the DMR card stays "Voice not decoded".
Nothing in the repository names, ships or links a decoder.

## `{n}.frames`

A flat run of **10-byte records**, one per 20 ms AMBE+2 frame, with no header:

| Bytes | Content |
| --- | --- |
| 1 | Status. `0`: the burst was located and its SYNC or EMB decoded. The 72 bits are **hard decisions** that may carry bit errors: there is no confidence value and no per-burst error count in the file. `1`: an **erasure**, the burst was missing or unusable and the payload is zero, so a decoder should conceal it |
| 9 | The frame's 72 bits, most significant bit first |

Each voice burst gives three frames. A burst carries 216 vocoder bits (ETSI TS 102 361-1 6.1: the first 108 bits of the
burst, then the last 108 bits, around the 48-bit SYNC or EMB field in the middle). They are cut, in the order the
burst places them, into frames of bits 0-71, 72-143 and 144-215 of that 216-bit run. Each bit comes from its symbol by ETSI TS 102 361-1 Table 10.3 (`01` is +3, `00` is +1, `10` is -1, `11` is -3, the first bit of the dibit first); no bit is reordered, inverted or corrected.

Bursts are written in superframe order, A to F (a superframe is six bursts, 360 ms), so three records are 60 ms of
voice in the decoder WAV. Use the description's `record_t0_s` to place records on the capture clock. A burst of a superframe that was not decoded is three
erasure records, in its place. A whole superframe missing between two found ones (its voice SYNC was not found) is 18
erasure records, so the time stays right. A superframe at the end of the over that is unfinished is padded to six bursts with erasures (a burst that never arrived is an erasure). Bursts before the first found superframe are not filled.

**Continuous key-ups get no file.** When the bursts come every 30 ms (`dmr_continuous`) the bursts of two logical channels can interleave, so one voice stream cannot be told from the other, and a burst's three frames would not be 20 ms apart. `dmr` writes nothing and says so in its notes; direct mode, which is what a handheld sends, is unaffected.

## `{n}.json`

```json
{
  "format": "dmr-ambe72-v1",
  "frame_ms": 20,
  "frames": 3,
  "erasures": 0,
  "t0": 0.0607,
  "record_t0_s": [0.0607, 0.0807, 0.1007],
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
| `t0` | Seconds from the start of the analysed key-up (the detector's key-up start) to the first symbol of burst A of the first superframe found, which is where the first frame starts |
| `record_t0_s` | Key-up-relative time of each 20 ms record, in file order, including erasures. Available on new results. |
| `slot` | `1` or `2` when the SYNC says TDMA direct slot 1 or 2; `null` for MS or BS sourced SYNCs, which do not name a slot |
| `layout` | The layout above in one line |

A key-up that is analysed again keeps its files in the new revision when the DMR result is carried forward. The analyser reads the first 10 s of a key-up. Historical combined
`fsk4` results keep their original DMR frames in the revision.
