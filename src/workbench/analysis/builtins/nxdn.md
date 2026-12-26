# nxdn 2.1.1

Key-up scope. Measures a key-up that is **NXDN**, at either rate: NXDN48 (2400 symbols/s in a 6.25 kHz channel,
nominal +-1050 and +-350 Hz) or NXDN96 (4800 symbols/s, +-2400 and +-800 Hz). It reports the eye and the four levels
against the rate's nominal and what the frames say: the radio access number, the call's unit and group IDs, the
cipher type and a bit error estimate. The AMBE+2 voice frames are written to a frames file and handed to your own
decoder when one is set. It casts no verdict.

**Every figure is read through NXDN's standard receive filter**: the eye, the frame and CRC counts, the RAN, the call
and IDs, the BER, the frames file and the voice. A plain RRC filter is read beside it as a comparison only, under
names starting `plain_rrc_`. A transmitter that sends the wrong pulse is not flattered by a filter that suits it.

- **Gate.** Two steps. First a cheap clock test: a symbol clock line within 48 Hz of 2400 or 4800 Hz standing 10
  times above the median. When neither passes in Detect, the analyser checks each rate through its NXDN
  receive filter against the median within 10% of that rate. The reported `symbol_line` stays the raw reading.
  Then the decode must find **two frame sync words** (the 20-bit FSW, at most 1 bit wrong)
  a whole number of 192-symbol frames apart, and a frame on that grid whose LICH passes. Anything else (voice, M17,
  DMR, P25, a carrier, noise) gets **no nxdn result**: the revision's `nxdn.json` lists it under `skipped` with the
  reason. When both clock lines are there, the stronger rate is tried first. A key-up that passes the generic clock gate also gets an `fsk4`
  result (its generic eye).
- **Method.** On the first 10 s: the carrier is found and removed as `fsk4` does, the channel is discriminated at
  192 kS/s (80 samples per symbol at NXDN48, 40 at NXDN96) and viewed two ways: the **raw** discriminator and
  through the **NXDN receive filter** (`nxdn`: the spec's root-raised cosine, alpha 0.2, times x/sin(x), which undoes
  the sin(x)/x NXDN puts on transmit; the reverse of P25). The `nxdn` view is the headline: a transmitter that follows
  the spec reads the rate's nominal deviation there, and its symbol decisions are the ones the frames are read from.
  A **plain RRC** view (root-raised cosine alone) is measured and decoded beside it as a comparison, for radios that
  send plain RRC, off standard (the DM-32UV does). `nxdn_shaping` records the closer pulse match when the better eye
  reaches 6 dB and .2 opening with `nxdn_eye_margin` over .03, and the plain view's figures are `plain_rrc_*`.
- **A key-up only plain RRC can read.** When the standard filter finds no frames and plain RRC does, the result still
  says the key-up is NXDN: `sync` is true and `nxdn_standard_read` is false. The standard counts are zero, there is
  no `ber_*`, RAN, call or ID, and no frames file or voice is written. What plain RRC read is in `plain_rrc_*`.
  Deciding whether a key-up is NXDN at all (the clock test, and the recovery of a key-up whose clock line was too
  weak) may use either filter; nothing reported does.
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

Filters: `nxdn_standard_read` (true when the standard filter read the frames, false when only plain RRC did),
`nxdn_shaping` (`spec` or `plain_rrc`, absent on weak or tied eyes) and `nxdn_eye_margin`. Comparison only, through
plain RRC: `plain_rrc_outer_hz`, `plain_rrc_inner_hz`, `plain_rrc_eye_snr_db`, `plain_rrc_eye_open`,
`plain_rrc_frames`, and when it found frames `plain_rrc_frames_expected`, `plain_rrc_sacch_ok`,
`plain_rrc_facch1_ok`, `plain_rrc_ber_est`, `plain_rrc_ber_errors`, `plain_rrc_ber_bits`, `plain_rrc_ran`,
`plain_rrc_src` and `plain_rrc_dst`. The notes give both error rates side by side and say when the transmitter looks
off standard.

A result stored by nxdn 1.4.0 or earlier has `nxdn_decode_view` instead of `nxdn_standard_read`. When that reads
`plain_rrc`, its frame counts, BER, IDs and voice were read through plain RRC, and the card says so: analyse the run
again for the standard figures. The CSV puts such a result's frames and BER in the `nxdn_plain_rrc_*` columns and
leaves the standard ones empty.

Frames: `nxdn_frames`, `nxdn_frames_expected` (complete slots supported by the signal),
`nxdn_frame_share`, `nxdn_ran`, `nxdn_rans_seen`, `nxdn_rf_channel`, `nxdn_direction`, `nxdn_sacch_ok`,
`nxdn_facch1_ok`, `nxdn_messages` (`{"VCALL": 2, "TX_REL": 2}`).

Call (from a VCALL or TX_REL): `nxdn_call` (`group`, `individual`, `broadcast` or another type), `nxdn_src`,
`nxdn_dst`, `nxdn_call_from` (`facch1` or `sacch`), `nxdn_cipher` (`none`, `scramble`, `des`, `aes`), `nxdn_key_id`.

`ber_est` measures signalling disagreements through the standard receive filter, including any transmitted coding differences. It counts the bits that differ in the FSW and the LICH and the bits the Viterbi
decoder changed in the SACCH and FACCH1 blocks whose CRC passed, over the frames that were found. A lost frame and a
block whose CRC failed leave no trace, and the voice bits are never counted. `ber_bits` and `ber_frames` say what it
covers.

`ber_errors` is the numerator. The `nxdn_` groups `sync`, `lich_filler`, `sacch`, `facch1_first`
and `facch1_second` give `_errors` and `_bits`. The CRC-protected groups also give `_excluded`
in blocks. `nxdn_zero_sacch` counts all-zero SACCH blocks after descrambling.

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

## Frame share

From 2.1.0 the card, list and CSV count the slots between decoded frames and include damaged edge slots.
From 2.1.1 a known start (`nxdn_start_known`) requires a header (LICH function 0) preceded by a complete
192-symbol slot of padding or preamble with at most two distinct levels. VCALL can repeat in several headers
and during voice, so it never stops the search. A missing or inconclusive preceding slot leaves the start
unknown. A CRC-checked FACCH1 TX_REL confirms the end (`nxdn_end_known`).
An adjacent frame with valid LICH and nonzero, CRC-checked SACCH can establish a slot even if sync failed.
Outside those slots, an unconfirmed edge extends only over complete 192-symbol intervals
inside the RF signal. Each must contain at least 12 decisions at each level and each quarter must have a median
distance to the nearest level within a quarter of the level spacing. This excludes silence and repeating two-level
preambles. A repeating one- or two-symbol pattern across the last 32 symbols and the next 16 marks
a partial final frame. A whole quarter of repeating padding also stops the extension. Continuous four-level
modulation alone cannot identify the call boundary, so the edge still says
unknown. Lost slots reduce `nxdn_frame_share` and contribute no bits to BER. Older revisions lack the edge flags.

## Known gaps

- A real half-rate NXDN96 capture from a DM-32UV matches the voice records from an independent extraction. The
  AT-D890UV fixture checks automatic NXDN48 detection and decoding.
- Full-rate NXDN96 voice is unsupported. NXDN96 needs a readable half-rate voice option to extract voice.
- The nominal deviations are read at the receive filter's symbol instants.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those
  named above are not decoded.
- The first 10 s only.
- Without a readable boundary or enough continuous four-level signal, an edge stays unknown. Loss beyond
  the supported span cannot be measured. A full share then applies only to the observed span.
- Another four-level transmission straight after a call whose release was not read can count as lost NXDN frames,
  when almost no gap separates them and its symbols line up with the call's clock. The end still reads unknown.

Set `analysers.nxdn.mode` to `expect` or request a named re-run to attempt an eye measurement even when neither clock
meets the Detect threshold. Expect reports the frame count if it could run the search. See
[digital diagnostics](fsk4.md#digital-diagnostics).
