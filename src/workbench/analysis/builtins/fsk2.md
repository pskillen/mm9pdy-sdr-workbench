# fsk2 1.2.0

Key-up scope. A generic 2-FSK decoder driven by a **decode profile** (see `docs/reference/decode-profile.md`).
It reports what it found and never casts a verdict.

- Input: the demodulated frequency of the key-up (no context), at 48 kHz. Fewer than 256 samples gives
  `reason: "too short"`. Only the first 20 s of a longer key-up is searched, and a note says so.
- The method is the bench prototype's: 5-point median filter, a two-tone histogram, an occupancy check (under 0.65 of
  the samples on the two tones is "not a square FSK waveform"), a bit-period estimate from zero crossings, then a
  search over bit-clock scale 0.97 to 1.03, 8 phases, both polarities and both bit orders for the profile's sync word.
  The first candidate whose CRC passes wins, otherwise the best by (CRC ok, frame length found).
- What comes from the profile: the sync word, the frame lengths, the CRC variants (and the byte order of the two
  CRC bytes), the bit orders and polarities tried, and the fields to read. With the built-in `bk4819-2fsk@1` the
  result is the prototype's.
- Several profiles may be listed (a project's list; the default is `["bk4819-2fsk@1"]`). Each is tried and the best
  result is kept: CRC ok, then sync found, then looks like FSK.
- Values: `looks_like_fsk`, `sync_found`, `crc_ok`, `crc` (the variant, `-le` when the CRC bytes were little-endian),
  `bit_rate` (transition clock used for the eye), `decode_bit_rate` (successful search trial), `bit_rate_nominal` (the nearest of the profile's `bit_rates`), `tone_low_hz`, `tone_high_hz`,
  `tone_separation_hz`, `occupancy`, `bit_order`, `polarity`, `length`, `payload_hex`, `text`, `text_stripped`,
  `profile` (`name@version`), `profile_status`, `fields` (a dict of the profile's fields, empty unless a frame of a
  listed length was found) and `reason`.
- Eye values (only when a bit clock was found): `eye_snr_db`, `eye_open`, `level_low_hz`, `level_high_hz`, `decisions_reliable`, `decisions_reason`; the `density` and a `histogram` series come with them.
- Notes: `inferred` while the profile's status is `inferred`; a field's `expect` mismatch adds a note such as
  "version 2, expected 1". A mismatch on a `gate` field rejects the candidate instead.
- An unknown profile gives every key-up an error result naming the folders searched.

## Eye (2-FSK)

Since 1.1.0 the burst's two-level eye is kept, as the 4FSK analysers keep theirs. It is drawn at the measured bit rate,
80 columns across plus and minus one bit, in two views: `raw` (the discriminator as it is) and `decoder` (the 5-point
median filter the decoder slices on, the matched view). Each `density` entry carries its own `figures` (`level_low_hz`,
`level_high_hz`, `eye_snr_db`, `eye_open`) and a `histogram` series holds the decoder view's symbols. The headline
values are the decoder view's: `eye_snr_db` (half the gap between the tones over the RMS error), `eye_open` (1st
percentile of the high symbols against the 99th of the low, over the gap), `level_low_hz` and `level_high_hz` (the
cluster means). `decisions_reliable` is false, with a plain `decisions_reason`, when the eye SNR is under 6 dB: the
fitted levels are then not measurements. There is no eye when no bit clock was found. Memory and time are bounded:
at most 20,000 symbols are counted (every k-th symbol of a long burst), and the analyser still reads only the first
20 s. The same helper (`workbench.dsp.eye2`) serves the TEXT analysers, which fit it to their first packet.
