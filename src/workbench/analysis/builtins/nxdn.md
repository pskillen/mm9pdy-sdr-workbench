# nxdn 1.1.0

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
  through the **NXDN receive filter** (`nxdn`: the spec's root-raised cosine, alpha 0.2, times x/sin(x), which undoes
  the sin(x)/x NXDN puts on transmit; the reverse of P25). The `nxdn` view is the headline: a transmitter that follows
  the spec reads the rate's nominal deviation there. A **plain RRC** view (root-raised cosine alone) is measured beside
  it for radios that send plain RRC, off spec (the DM-32UV does): frames are sliced and decoded through whichever view
  has the more open eye (`nxdn_decode_view`), `nxdn_shaping` says which shape the transmitter matches, and the plain
  view's figures are `plain_rrc_*`. The headline deviation and eye stay the spec view's.
- **Decode** (`dsp/nxdn.py`, from the NXDN common air interface). Every symbol is decided, the frame grid is found
  from the FSWs and each frame is descrambled (a 9-bit sequence, x^9 + x^4 + 1, inverts the sign of the symbols it
  marks). Then: the **LICH** (RF channel type, functional channel, option, direction and a parity bit), the
  **SACCH** (de-interleaved, a punctured rate 1/2 convolutional code, CRC-6: the RAN and 18 bits of message) and,
  where the LICH says a half of the frame is signalling, the **FACCH1** (the same code, CRC-12: a VCALL or TX_REL
  with the call type, voice option, source, destination, cipher type and key ID). Four SACCHs of a superframe are put together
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

NXDN48 and half-rate NXDN96 (voice option 2) carry four 72-bit AMBE+2 records (20 ms each) per voice RF frame. At
half-rate NXDN96 the alternating FACCH1 frames take no audio time, and each lost voice RF frame yields four
erasures. The descrambled records go to `nxdn/{n}.frames` with a description in `nxdn/{n}.json` (`nxdn_voice_frames`
counts them, see docs/reference/nxdn-frames.md). When the owner names a
decoder in the workbench config (`decoders.nxdn`, see docs/guide/voice-decoder.md) it is run on the file and its WAV
is read like M17 voice: `voice_decoded`, `voice_reason`, `voice_decoder`, `voice_decoder_sha256`, `voice_codec`
(2450, AMBE+2), `voice_s`, `voice_frames`, `voice_frames_missing`, the level readings and flags, `voice_file` and
`voice_mp3_file` (`nxdn/k{n:02d}-voice.wav`). A call read as ciphered (`nxdn_cipher` not `none`) is not handed to the
decoder: its file is still written, as cipher text, with a note, and with a decoder set `voice_decoded` is false with
the reason. Extractable frames from a call with an unread cipher are handed over.

## Known gaps

- The gate's 2400 Bd clock line is weaker on spec-shaped NXDN48 than it was on the old (wrong) pulse, so nxdn's own
  automatic detection is affected too: a clean synthetic 3-superframe spec call reads a line of 6 at 30 dB carrier SNR
  (gate: 10) and is skipped as "no clock", 16 at 35 dB; the same call sent as plain RRC reads 16 at 30 dB, and a short
  (two-superframe) spec call fails at several SNRs. The real D890 key-ups pass. A weak spec NXDN48 signal is measured
  with Analyse as NXDN (Expect). The gate is not redesigned here.
- A real half-rate NXDN96 capture from a DM-32UV matches the voice records from an independent extraction. The
  other checks use synthetic calls.
- Full-rate NXDN96 voice is unsupported. NXDN96 needs a readable half-rate voice option to extract voice.
- The nominal deviations are read at the receive filter's symbol instants.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those
  named above are not decoded.
- The gate's clock line drowns early at NXDN48: on synthetic calls an NXDN48 key-up loses it while its eye is still
  wide open (about 29 dB of eye SNR), so a weak NXDN48 signal is skipped as "no clock" rather than measured. NXDN96
  keeps its line down to a far weaker signal.
- The first 10 s only.

Set `analysers.nxdn.mode` to `expect` or request a named re-run to attempt an eye measurement even when neither clock
meets the Detect threshold. Expect reports the frame count if it could run the search. See
[digital diagnostics](fsk4.md#digital-diagnostics).
