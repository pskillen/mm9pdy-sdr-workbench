# nxdn: NXDN eye, frames and voice

**Status:** In progress: tested on synthetic signals only; a real-radio check is pending.

The built-in `nxdn` analyser (key-up scope) measures an **NXDN** transmission at either rate: **NXDN48** (2400
symbols/s, a 6.25 kHz channel, nominal +-1050 Hz outer and +-350 Hz inner) or **NXDN96** (4800 symbols/s, a 12.5 kHz
channel, +-2400 and +-800 Hz). It reports the eye and levels through NXDN's own receive filter, decodes the frames
(the radio access number, the RF channel and direction, the call's type, source and destination, the cipher type and
key ID), estimates the bit error rate from the codes and, for NXDN48, writes the AMBE+2 voice frames and hands them to
your own NXDN voice decoder when you set one. The code is `src/workbench/analysis/builtins/nxdn.py` and
`src/workbench/dsp/nxdn.py`; the analyser's page in the Catalog (`builtins/nxdn.md`) lists every value.

It runs on every key-up beside the other analysers. Its gate needs a 2400 or 4800 Bd symbol clock line, then two NXDN
frame sync words a whole number of frames apart and a frame whose LICH passes, so voice, M17, DMR, P25, a carrier
and noise get no result. They are listed with the reason under `skipped` in the revision's `nxdn.json`: "no 2400 or
4800 Bd symbol clock" or "no NXDN frame sync". An NXDN96 key-up also gets an `fsk4` result: `fsk4` measures any
4800 Bd 4-level signal.

## What a result holds

| Part | Content |
| --- | --- |
| `values` | The eye figures (with `nxdn_rate` and the rate's nominal deviations), the `nxdn_*` frame and call values, `ber_*` and, with a decoder set, the `voice_*` values |
| `table` | The raw and `nxdn` views: outer, inner, ratio, eye SNR, eye opening and the four levels |
| `density` | The two eyes as 2-D histograms (96 by 80), like `fsk4`'s |
| `series` | `histogram`: the symbol values of the `nxdn` view |
| `notes` | The view used, a closed eye's reason, lost frames, BER coverage, a ciphered call, NXDN96 voice, the voice notes |

In the revision the shared `nxdn.json` keeps a light copy (values, units and notes) and `nxdn/k{n:02d}.json` the whole
result; `GET .../keyups/{n}` puts it back. The voice frames are `nxdn/{n}.frames` and `nxdn/{n}.json`
([NXDN frames file](../../reference/nxdn-frames.md)) and the decoded voice `nxdn/k{n:02d}-voice.wav` (and `.mp3`),
served by the same `GET .../revs/{rev}/voice/{n}.wav` route as M17 voice.

The Inspector shows the result as an **NXDN** card: the call line (the rate, the RAN, the call type with its
destination and source, clear, encrypted or cipher not read), the frame count with the RF channel, direction and
messages, the eye line against the rate's nominal and the FEC BER, then the **Decoded voice** row when a decoder ran
(Play, the level line naming AMBE+2, the WAV and MP3), or a line pointing at the guide when an NXDN48 key-up has
voice frames and no decoder is set, or a line saying NXDN96 voice is not handled. Every value, the table, the two eyes
and the histogram open under it.

## Voice

An NXDN48 frame is 80 ms and carries, in each half that is voice, two 72-bit AMBE+2 frames of 20 ms: the same
vocoder frame size as DMR. The analyser descrambles them and writes them undecoded to `nxdn/{n}.frames`, four records
per frame; a half that carried a FACCH1 and a frame that was lost are erasure records, so the file's time stays right.
The workbench has no AMBE+2 decoder: when the owner sets one in the workbench config (`decoders.nxdn`, the same shape
as `decoders.dmr`; see [Voice decoder](../../guide/voice-decoder.md)), the analysis runs it once per key-up on that
file and reads the WAV it writes like M17 voice: the same readings, flags, WAV and MP3, with `voice_codec` 2450
(AMBE+2).

A call read as ciphered (`nxdn_cipher` is `scramble`, `des` or `aes`) is never handed to the decoder: its frames file
is written, as cipher text, with a note, and with a decoder set `voice_decoded` is false with the reason. A call whose
cipher was not read (no VCALL heard: no header and no whole superframe of SACCHs, only a TX_REL) is decoded, as P25
does. A decoder that fails, hangs or writes the wrong kind of WAV costs the key-up only its voice. Nothing in the
repository names, ships or links a decoder.

**NXDN96 voice is not handled.** Its full-rate voice frame is a different size; an NXDN96 key-up gets its eye,
levels, frames and call, a note saying its voice is not handled, and no frames file.

## The spec constants and how they were checked

The decoder is written from the NXDN common air interface's structure.

| Constant | Check |
| --- | --- |
| Scrambler: PN9 x^9 + x^4 + 1 from `0E4`, one bit per symbol after the FSW, a 1 inverting the symbol's sign | The 182 bits equal an independent implementation's 48-byte scrambler table (tested) |
| FSW `CDF59` (20 bits), the dibit to symbol map | From the spec; not cross-checked |
| LICH: RF channel, functional channel, option, direction, even parity over the top four bits, each bit followed by a 1 | From the spec; not cross-checked |
| SACCH and FACCH1: rate 1/2 K=5 convolutional code (the M17 polynomials), puncture patterns, CRC-6 and CRC-12 (register all ones), interleave tables | From the spec; the encode and decode round-trip in the tests, but no table was cross-checked |
| VCALL and TX_REL layouts, call types, cipher types | From the spec; not cross-checked |
| The NXDN transmit pulse (root-raised cosine alpha 0.2 times x/sin(x)) and receive filter | From the spec; an ideal symbol reads the nominal at the symbol instant (tested) |

## Known gaps

- **Real-radio check pending.** Everything is tested on signals synthesised from the spec. The levels, the frame
  decode and the voice path need a real NXDN transmitter and a real decoder before they are trusted.
- **Constants not cross-checked:** only the scrambler was compared with an independent implementation; the FSW, the
  LICH, the SACCH and FACCH1 codes and interleaves and the message layouts were not (see above). The frames file's
  claim that its 72-bit frames are DMR's on-air layout has not been tried on a real decoder.
- **NXDN96 voice** is not written or decoded; the eye, levels and call are measured at both rates.
- The gate's clock line drowns early at NXDN48: on synthetic calls an NXDN48 key-up loses it while its eye is still
  wide open (about 29 dB of eye SNR), so a weak NXDN48 signal is skipped as "no clock" rather than measured. NXDN96
  keeps its line down to a far weaker signal.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those named
  above are not decoded.
- The first 10 s of a key-up only, as in `fsk4`.
- The results list and `keyups.csv` have no NXDN columns, and the Inspector header's voice badges come from `fsk4`
  only; `results.json` and project tests have every value.
