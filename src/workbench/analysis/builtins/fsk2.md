# fsk2 1.0.0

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
  `bit_rate`, `bit_rate_nominal` (the nearest of the profile's `bit_rates`), `tone_low_hz`, `tone_high_hz`,
  `tone_separation_hz`, `occupancy`, `bit_order`, `polarity`, `length`, `payload_hex`, `text`, `text_stripped`,
  `profile` (`name@version`), `profile_status`, `fields` (a dict of the profile's fields, empty unless a frame of a
  listed length was found) and `reason`.
- Notes: `inferred` while the profile's status is `inferred`; a field's `expect` mismatch adds a note such as
  "version 2, expected 1". A mismatch on a `gate` field rejects the candidate instead.
- An unknown profile gives every key-up an error result naming the folders searched.
