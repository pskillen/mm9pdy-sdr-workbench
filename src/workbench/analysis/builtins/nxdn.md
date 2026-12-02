# nxdn 1.0.0

Key-up scope. Measures a key-up that is **NXDN**, at either rate: NXDN48 (2400 symbols/s in a 6.25 kHz channel,
nominal +-1050 and +-350 Hz) or NXDN96 (4800 symbols/s, +-2400 and +-800 Hz). It reports the eye and the four levels
against the rate's nominal and what the frames say: the radio access number, the call's unit and group IDs, the
cipher type and a bit error estimate. The AMBE+2 voice frames are written to a frames file and handed to your own
decoder when one is set. It casts no verdict.

- **Gate.** Two steps. First a cheap clock test: a symbol clock line within 48 Hz of 2400 or 4800 Hz standing 10
  times above the median. Then the decode must find **two frame sync words** (the 20-bit FSW, at most 1 bit wrong)
  a whole number of 192-symbol frames apart, and a frame on that grid whose LICH passes. Anything else (voice, M17,
  DMR, P25, a carrier, noise) gets **no nxdn result**: the revision's `nxdn.json` lists it under `skipped` with the
  reason. When both clock lines are there, the stronger rate is tried first. An NXDN96 key-up also gets an `fsk4`
  result (its generic 4800 Bd eye).
- **Method.** On the first 10 s: the carrier is found and removed as `fsk4` does, the channel is discriminated at
  192 kS/s (80 samples per symbol at NXDN48, 40 at NXDN96) and viewed two ways: the **raw** discriminator and
  through the **NXDN receive filter** (`nxdn`: a root-raised cosine, alpha 0.2, and an integrate over one symbol,
  which undoes the transmitter's x/sin(x) shaping). The `nxdn` view is the headline: an ideal transmitter reads the
  rate's nominal deviation there.
- **Decode** (`dsp/nxdn.py`, from the NXDN common air interface). Every symbol is decided, the frame grid is found
  from the FSWs and each frame is descrambled (a 9-bit sequence, x^9 + x^4 + 1, inverts the sign of the symbols it
  marks). Then: the **LICH** (RF channel type, functional channel, option, direction and a parity bit), the
  **SACCH** (de-interleaved, a punctured rate 1/2 convolutional code, CRC-6: the RAN and 18 bits of message) and,
  where the LICH says a half of the frame is signalling, the **FACCH1** (the same code, CRC-12: a VCALL or TX_REL
  with the call type, source, destination, cipher type and key ID). Four SACCHs of a superframe are put together
  into the same call message, so the IDs are read from a call whose header was missed.
- **Can the decisions be trusted?** As in `fsk4`: under 6 dB of eye SNR `decisions_reliable` is false, with the
  plain reason as a note, and the figures against the nominal are left out.

## Values

Eye: `nxdn_rate` (48 or 96), `symbol_rate_hz`, `symbol_line`, `carrier_offset_hz`, `symbols`, `analysed_s`,
`outer_hz`, `inner_hz`, `ratio`, `eye_snr_db`, `eye_open`, `eye_open_raw`, `decisions_reliable`, `decisions_reason`,
`nominal_outer_hz`, `nominal_inner_hz`, and when the decisions are trusted `outer_vs_nominal_pct` and
`inner_vs_nominal_pct`. The `table` holds both views and `density` both eyes.

Frames: `nxdn_frames`, `nxdn_frames_expected` (the frame slots from the first frame found to the last),
`nxdn_frame_share`, `nxdn_ran`, `nxdn_rans_seen`, `nxdn_rf_channel`, `nxdn_direction`, `nxdn_sacch_ok`,
`nxdn_facch1_ok`, `nxdn_messages` (`{"VCALL": 2, "TX_REL": 2}`).

Call (from a VCALL or TX_REL): `nxdn_call` (`group`, `individual`, `broadcast` or another type), `nxdn_src`,
`nxdn_dst`, `nxdn_call_from` (`facch1` or `sacch`), `nxdn_cipher` (`none`, `scramble`, `des`, `aes`), `nxdn_key_id`.

`ber_est` is a **lower bound**: it counts the bits that differ in the FSW and the LICH and the bits the Viterbi
decoder changed in the SACCH and FACCH1 blocks whose CRC passed, over the frames that were found. A lost frame and a
block whose CRC failed leave no trace, and the voice bits are never counted. `ber_bits` and `ber_frames` say what it
covers.

## Voice

An NXDN48 voice frame carries four 72-bit AMBE+2 frames (20 ms each), the same vocoder frame as DMR. They are
written, undecoded and descrambled, to `nxdn/{n}.frames` with a description in `nxdn/{n}.json` (`nxdn_voice_frames`
counts them; see docs/reference/nxdn-frames.md). **The workbench does not decode them.** When the owner names a
decoder in the workbench config (`decoders.nxdn`, see docs/guide/voice-decoder.md) it is run on the file and its WAV
is read like M17 voice: `voice_decoded`, `voice_reason`, `voice_decoder`, `voice_decoder_sha256`, `voice_codec`
(2450, AMBE+2), `voice_s`, `voice_frames`, `voice_frames_missing`, the level readings and flags, `voice_file` and
`voice_mp3_file` (`nxdn/k{n:02d}-voice.wav`). A call read as ciphered (`nxdn_cipher` not `none`) is not handed to the
decoder: its file is still written, as cipher text, with a note, and with a decoder set `voice_decoded` is false with
the reason. A call whose cipher was not read (no VCALL heard, only a TX_REL) is handed over. An NXDN96 key-up gets a
note saying its voice is not handled and no frames file.

## Known gaps

- Checked on synthetic signals built from the spec only; no real NXDN radio has been through it. The scrambler was
  checked against an independent implementation's table; the FSW, LICH, SACCH and FACCH1 codes, interleaves and
  message layouts were not cross-checked.
- NXDN96 voice is not written to a frames file (its full-rate vocoder frame is a different size); the eye, levels
  and call decode work at both rates.
- The nominal deviations are read at the receive filter's symbol instants.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those
  named above are not decoded.
- The gate's clock line drowns early at NXDN48: on synthetic calls an NXDN48 key-up loses it while its eye is still
  wide open (about 29 dB of eye SNR), so a weak NXDN48 signal is skipped as "no clock" rather than measured. NXDN96
  keeps its line down to a far weaker signal.
- The first 10 s only.

A project with an `analysers.nxdn` entry or a named NXDN re-run can measure the eye and deviation with a valid clock
when there is no frame sync. The frame and call fields need sync.
