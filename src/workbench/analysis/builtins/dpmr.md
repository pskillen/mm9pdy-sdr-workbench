# dpmr 1.0.0

Key-up scope. Measures a key-up that is **dPMR** direct voice (dPMR446 and Mode 1: 2400 symbols/s 4FSK in a 6.25 kHz
channel, nominal +-1050 and +-350 Hz). It reports the eye and the four levels against the nominal and what the frames
say: the colour code, the called and own IDs, the call mode and format, frame counts and a bit error estimate over the
signalling. The AMBE+2 voice frames are written to a frames file and handed to your own decoder when one is set. It
casts no verdict. The frame structure is from ETSI TS 102 490 (dPMR446) and TS 102 658 (Mode 1); the clause numbers
below are TS 102 490's unless they say otherwise.

- **Gate.** Two steps. First a cheap clock test: a symbol clock line within 48 Hz of 2400 Hz standing 10 times above
  the median. When the raw discriminator fails it in Detect, the test is repeated through the standard receive filter
  and through a plain RRC filter, each against the median within 10 % of 2400 Hz (this only decides whether to
  measure): a standard-shaped transmitter under
  speech often leaves a raw line too weak. `symbol_line` stays the raw reading. Then the decode must find the
  **192-symbol frame grid** (a header's 48-bit FS1 with a header block that passes its CRC, or two 24-bit FS2 words a
  whole number of 384 symbols apart) **and at least one header or control channel block whose CRC passes**. Anything
  else (NXDN48, which has the same clock and frame length, DMR, M17, P25, voice, 2FSK data, a carrier, noise) gets
  **no dpmr result**: the revision's `dpmr.json` lists it under `skipped` with the reason, "no 2400 Bd symbol clock"
  or "no dPMR frame sync".
- **Method.** On the first 10 s: the carrier is found and removed as `fsk4` does, the channel is discriminated at
  192 kS/s (80 samples per symbol) and viewed two ways: the **raw** discriminator and through the **standard receive
  filter** (`dpmr`: root-raised cosine alpha 0.2 times x/sin(x), clause 12.2.2.2, the same pair NXDN uses). The `dpmr`
  view is the headline: a transmitter that follows the standard reads +-1050 / +-350 Hz there. **Everything the
  result reports is read through this filter**: frame counts, checks, colour code, IDs, the error estimate, the
  frames file and the voice. This is what a receiver built to the standard would read.
- **The plain RRC comparison.** A **plain RRC** view (root-raised cosine alone) is measured and decoded beside it,
  for comparison only, in the `plain_rrc_*` values. It is never chosen. The notes put the two side by side
  ("Signalling errors: 0.55 % through the standard filter (15 of 2712 bits), 0.00 % through plain RRC (0 of 2712
  bits)."). `dpmr_shaping` records the closer pulse match when the better eye reaches 6 dB and 0.2 opening with
  `dpmr_eye_margin` over 0.03; `plain_rrc` there means the transmitter looks off standard.
- **dPMR that the standard filter cannot read.** When the standard filter finds no frame that passes its checks and
  plain RRC does, the key-up is still a dPMR result, with `dpmr_standard_read` false and a plain note. The standard
  counts are zero, there is no error estimate, no ID, no frames file and no voice. Only the `plain_rrc_*` values say
  what plain RRC read.
- **Decode** (`dsp/dpmr.py`). Every symbol is decided (01 is +3, 00 +1, 10 -1, 11 -3, clause 7.1) and the grid is
  found from the sync words: FS1 `57FF5F75D577`, FS2 `5FF77D`, FS3 `7DDFF5` (clauses 6.1.1 to 6.1.3). A payload
  frame is 24 bits of FS2 or of the colour code, in turn, then the 72-bit control channel and four 72-bit vocoder
  frames (clause 5.1). Each coded block is descrambled (x^9 + x^5 + 1 preset to ones and restarted per block, clause
  7.4), de-interleaved and corrected with the shortened Hamming (12,8) code (clause 7.3), then checked: the
  **control channel** (CRC-7, clause 7.6: frame number, half of the called or own ID, mode, version, format,
  emergency priority and slow data), the two **header** blocks (CRC-8, clause 7.7: header type, both IDs, mode,
  version, format) and the two **end** blocks (CRC-7, clause 7.8). The **colour code** is the 24-bit channel code
  nearest to what was received, within 3 bits, by majority over the frames (clause 6.1.5; the 64 codes are TS 102
  658 Table 6.1, of which TS 102 490 clause 8.1.2 uses numbers 1 to 16 as group A and 48 to 63 as group B).
- **A value whose check failed is never a reading.** IDs, mode and format come from a header block whose CRC passed,
  or from control channel frames whose CRC passed (both halves of an ID are needed: frames 1 and 2 carry the called
  ID, 3 and 4 the own ID). `dpmr_ids_from` says which. A side that was not read is absent.
- **Can the decisions be trusted?** As in `fsk4`: under 6 dB of eye SNR `decisions_reliable` is false, with the
  plain reason as a note, and the figures against the nominal are left out.

## Values

Eye: `symbol_rate_hz`, `symbol_line`, `carrier_offset_hz`, `symbols`, `analysed_s`, `outer_hz`, `inner_hz`, `ratio`,
`eye_snr_db`, `eye_open`, `eye_open_raw`, `decisions_reliable`, `decisions_reason`, `nominal_outer_hz`,
`nominal_inner_hz`, and when the decisions are trusted `outer_vs_nominal_pct` and `inner_vs_nominal_pct`. The two
views: `dpmr_standard_read`, `dpmr_shaping`, `dpmr_eye_margin`, and the plain RRC comparison: `plain_rrc_outer_hz`,
`plain_rrc_inner_hz`, `plain_rrc_eye_snr_db`, `plain_rrc_eye_open`, `plain_rrc_frames`, `plain_rrc_frames_expected`,
`plain_rrc_cch_ok`, `plain_rrc_cch_failed`, `plain_rrc_header_ok`, `plain_rrc_end_ok`, `plain_rrc_ber_est`,
`plain_rrc_ber_errors`, `plain_rrc_ber_bits`, `plain_rrc_colour_code`, `plain_rrc_called_id`, `plain_rrc_own_id`. The `table` holds the raw and `dpmr` views and
`density` both eyes.

Frames: `dpmr_frames`, `dpmr_frames_expected` (the frame slots a payload frame was expected in: from the slot after
the header, when it passed its CRC, to the slot before the end frame, when it was read), `dpmr_start_known` and
`dpmr_end_known` (false when that edge was not read: frames lost there cannot be counted, the count is then taken
from the first or to the last frame found and is a minimum, and a note says so), `dpmr_frame_share`, `dpmr_cch_ok` and `dpmr_cch_failed` (control channels whose CRC passed and failed),
`dpmr_header_ok` and `dpmr_end_ok` (0 to 2: each is sent twice), `dpmr_header_type`, `dpmr_voice_frames`.

Colour code: `dpmr_colour_code` (the 24 bits in hex, `577577`), `dpmr_colour_number` (0 to 63),
`dpmr_colour_group` (`A`, `B` or null), `dpmr_colour_codes_seen` (codes read in at least two slots: one misread
slot is not a second code).

Call: `dpmr_called_id` and `dpmr_own_id` (the raw 24 bits, `0x01FFFF`), `dpmr_called` and `dpmr_own` (what the spec
makes of them), `dpmr_addressing`, `dpmr_ids_from` (`header` or `cch`), `dpmr_mode` (`voice`, `voice + slow data`,
`data type 1`, ..., clause 5.7), `dpmr_format` (`all call` or `peer-to-peer`, clause 5.8), `dpmr_version` (0 is
standard content, clause 5.16), `dpmr_emergency`.

How an ID is read (`dpmr_addressing`):

- `isf`: a group A colour code and the low 16 bits all ones. This is the Initial Services addressing of clause 8.1.1:
  the top 8 bits are the Common ID. `0x01FFFF` reads "Common ID 1" and `0xFFFFFF` "All call (Common ID 255)".
- `dialled`: any other ID up to `0xDF6767`, converted to seven dialled digits (0 to 9 and `*`) by the B2 rule of
  TS 102 658 annex A clause A.2.1.1.6.1: `0x1B91FD` reads "1234567". `all talkgroup` covers the reserved values of
  its Tables A.3 and A.4.
- `unknown`: outside both. Read the raw value.

`ber_est` measures signalling disagreements. It counts the bits that differ in the sync words and colour codes and
the bits the Hamming code changed in the header, control channel and end blocks whose CRC passed, over the frames
that were found. A lost frame and a block whose CRC failed leave no trace, and the voice bits are never counted.
The blocks that fail hold the most errors, so the estimate reads low as errors rise (a true 5 % reads about 3.8 %,
10 % about 7 %): when any block failed, a note and the card call it a lower bound.
`ber_errors` is the numerator; `ber_bits` and `ber_frames` say what it covers. The `dpmr_` groups `sync`, `colour`,
`cch`, `header` and `end` give `_errors` and `_bits`; the CRC-protected ones also give `_excluded` in blocks.

## Voice

Each payload frame of a voice call carries four 72-bit AMBE+2 frames of 20 ms. They go to `dpmr/{n}.frames` as the
standard receive filter read them, as they are on air (dPMR does not scramble them) with a description in `dpmr/{n}.json` (`dpmr_voice_frames` counts them, see
docs/reference/dpmr-frames.md). A lost payload frame gives four erasures. When the owner names a decoder in the
workbench config (`decoders.dpmr`, see docs/guide/voice-decoder.md) it is run on the file and its WAV is read like
M17 voice: `voice_decoded`, `voice_reason`, `voice_decoder`, `voice_decoder_sha256`, `voice_codec` (2450, AMBE+2),
`voice_s`, `voice_frames`, `voice_frames_missing`, the level readings and flags, `voice_file` and `voice_mp3_file`
(`dpmr/k{n:02d}-voice.wav`).

Voice is handed to the decoder only when the call is read as plain voice:

- A **data** call (mode data type 1, 2 or packet) has no voice: no frames file is written.
- A frame of a "voice + appended data" call that carries data is an erasure.
- A call whose **version is not 0** is not marked as standard content. dPMR has no cipher flag: that field is where a
  maker's scrambling or encryption sits, so the frames file is written, with a note, but never handed to the decoder,
  and with a decoder set `voice_decoded` is false with the reason.

## Known gaps

- Direct radio-to-radio voice only. Repeater and trunked operation (TS 102 658 Modes 2 and 3), the data modes'
  payload, slow data, packet data (FS4) and acknowledgements are not decoded.
- Scrambled or encrypted voice that a radio sends with version 0 cannot be told from clear voice and is handed to the
  decoder.
- Checked against two radios, both sending Common ID 1 on colour code 1. The dialled-digit reading is checked against
  the spec's examples only.
- The first 10 s only.

Set `analysers.dpmr.mode` to `expect` or request a named re-run to get a diagnostic even when there is no frame sync.
See [digital diagnostics](fsk4.md#digital-diagnostics).
