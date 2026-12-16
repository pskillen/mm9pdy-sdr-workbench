# nxdn: NXDN eye, frames and voice

The built-in `nxdn` analyser (key-up scope) measures an **NXDN** transmission at either rate: **NXDN48** (2400
symbols/s, a 6.25 kHz channel, nominal +-1050 Hz outer and +-350 Hz inner) or **NXDN96** (4800 symbols/s, a 12.5 kHz
channel, +-2400 and +-800 Hz). It reports the eye and levels through NXDN's own receive filter, decodes the frames
(the radio access number, the RF channel and direction, the call's type, source and destination, the cipher type and
key ID) and estimates the bit error rate from the codes. It writes AMBE+2 voice frames from NXDN48 and half-rate
NXDN96 calls and hands them to your own NXDN voice decoder when you set one. The code is
`src/workbench/analysis/builtins/nxdn.py` and
`src/workbench/dsp/nxdn.py`; the analyser's page in the Catalog (`builtins/nxdn.md`) lists every value.

In Detect it runs on every key-up beside the other analysers. Its gate needs a 2400 or 4800 Bd symbol clock line, then two NXDN
frame sync words a whole number of frames apart and a frame whose LICH passes, so voice, M17, DMR, P25, a carrier
and noise get no result. They are listed with the reason under `skipped` in the revision's `nxdn.json`: "no 2400 or
4800 Bd symbol clock" or "no NXDN frame sync". A key-up that passes the generic `fsk4` gate also gets an `fsk4` result: `fsk4` measures any 4-level
signal at 4800 Bd or 2400 Bd (NXDN48 at 2400, with the α 0.2 receive filter and the nominal ±1050 / ±350 Hz). A weak
NXDN48 key-up does not pass that gate on its own, so choosing **Analyse as: NXDN** on a key-up also measures `fsk4`
in Expect, giving the Eye card at 2400 Bd next to the NXDN card.

In Detect this gate requires its own frame sync. Expect can return a diagnostic without sync, marked
`values.sync: false`; Off excludes the mode.

For a joined or manually selected key-up, each [RF candidate](transmission-candidates.md) gets its own clock, eye
and frame sync search. When candidate evidence is inconclusive, the analyser can search the capped prefix for
sync. The card and existing downloads describe the first confirmed over with voice, or the first confirmed over
if all are signalling.

## What a result holds

| Part | Content |
| --- | --- |
| `values` | The eye figures (with `nxdn_rate` and the rate's nominal deviations), the `nxdn_*` frame and call values, `ber_*` and, with a decoder set, the `voice_*` values |
| `table` | The raw and `nxdn` views: outer, inner, ratio, eye SNR, eye opening and the four levels |
| `density` | The two eyes as 2-D histograms (96 by 80), like `fsk4`'s |
| `series` | `histogram`: the symbol values of the `nxdn` view |
| `voice_map` | Analysed bounds and ordered transmissions with RF and voice times, received and missing record counts, plain reasons and coverage runs. Present in the full result when there are transmissions to report. |
| `notes` | The view used, a closed eye's reason, lost frames, BER coverage, a ciphered call, NXDN96 voice, the voice notes |

In the revision the shared `nxdn.json` keeps a light copy (values, units and notes) and `nxdn/k{n:02d}.json` the whole
result; `GET .../keyups/{n}` puts it back. The voice frames are `nxdn/{n}.frames` and `nxdn/{n}.json`
([NXDN frames file](../../reference/nxdn-frames.md)) and the decoded voice `nxdn/k{n:02d}-voice.wav` (and `.mp3`),
served by the same `GET .../revs/{rev}/voice/{n}.wav` route as M17 voice.

The Inspector shows the result as an **NXDN** card: the call line (the rate, the RAN, the call type with its
destination and source, clear, encrypted or cipher not read), the frame count with the RF channel, direction and
messages, the eye line against the rate's nominal and the FEC BER, then the **Decoded voice** row when a decoder ran
(Play, the level line naming AMBE+2, the WAV and MP3). When voice frames are available and no decoder is set, the card
points to the voice decoder guide. Full-rate NXDN96 gets an unsupported voice note. Under the voice row the card draws
the **two eyes** (raw, and the view through the NXDN receive filter as the headline "(matched)" eye), a line for the transmit shaping,, the figures table
(outer, inner, ratio, eye SNR and opening for both views) and the **symbol histogram**, in the same look as the Eye and
DMR cards: nominal levels dashed (±1050 / ±350 Hz at NXDN48, ±2400 / ±800 Hz at NXDN96), short yellow ticks at the
fitted levels, a caption per eye, click to enlarge. On a closed eye (`decisions_reliable` false) an **Unreliable** line
gives the analyser's reason, the fitted ticks are left out and the Outer, Inner and Ratio rows are struck through; the
eyes, histogram, opening and SNR are still drawn. Every value, the table and the notes open under it ("nxdn values");
the plots are not drawn twice. The card is the shared digital mode card, the same component the P25 card uses; each mode
supplies only its lines, matched view and nominal levels. A key-up with no frame sync stays the plain analyser card.

## Voice

NXDN48 and half-rate NXDN96 carry the same 72-bit AMBE+2 records, each representing 20 ms of audio. The analyser
descrambles them and writes them to `nxdn/{n}.frames`. At NXDN48, FACCH1 halves yield two erasures. At half-rate
NXDN96 (voice option 2), each voice RF frame contains four records and alternates with a FACCH1 frame, which adds
no audio time. A missing voice RF frame yields four erasures at either rate.
The workbench has no AMBE+2 decoder: when the owner sets one in the workbench config (`decoders.nxdn`, the same shape
as `decoders.dmr`; see [Voice decoder](../../guide/voice-decoder.md)), the analysis runs it independently for each over eligible for voice decode
and reads the returned WAV like M17 voice: the same readings, flags, WAV and MP3, with `voice_codec` 2450
(AMBE+2).

A call read as ciphered (`nxdn_cipher` is `scramble`, `des` or `aes`) is never handed to the decoder: its frames file
is written, as cipher text, with a note, and with a decoder set `voice_decoded` is false with the reason. A call whose
cipher was not read can still be decoded when the voice format is known. A decoder that fails, hangs or writes the
wrong kind of WAV affects voice coverage for that over.

The real-capture test analyses an over from a DM-32UV. It checks that the SHA-256 digest of the 40 extracted
half-rate NXDN96 records matches the digest from an independent extraction and that there are zero erasures.

`voice_t0_s` gives the capture time of WAV sample zero at the first voiced RF frame sync plus 20 ms for
NXDN48 or 10 ms for NXDN96. The Inspector uses that origin for a single over.
A joined span uses the capture-timed listen WAV when any over is playable. The card plays the primary WAV.

## The spec constants and how they were checked

The decoder is written from the NXDN common air interface's structure.

| Constant | Check |
| --- | --- |
| Scrambler: PN9 x^9 + x^4 + 1 from `0E4`, one bit per symbol after the FSW, a 1 inverting the symbol's sign | The 182 bits equal an independent implementation's 48-byte scrambler table (tested) |
| FSW `CDF59` (20 bits), the dibit to symbol map | From the spec; not cross-checked |
| LICH: RF channel, functional channel, option, direction, even parity over the top four bits, each bit followed by a 1 | From the spec; not cross-checked |
| SACCH and FACCH1: rate 1/2 K=5 convolutional code (the M17 polynomials), puncture patterns, CRC-6 and CRC-12 (register all ones), interleave tables | From the spec; the encode and decode round-trip in the tests, but no table was cross-checked |
| VCALL and TX_REL layouts, call types, cipher types | From the spec; not cross-checked |
| The NXDN transmit pulse (TS 1-A section 3.4: root-raised cosine alpha 0.2 times sin(x)/x) and receive filter (section 3.5: the same root-raised cosine times x/sin(x)), the same at both rates | From the spec; transmit and receive are a Nyquist pair that reads the nominal at the symbol instant, the section 3.6 reference tone (+3 +3 -3 -3 peaks at 4/pi of the nominal outer, 1337 Hz at 1050) comes out within 1.2 % (1354 Hz), and a real AT-D890UV NXDN48 capture decodes through it (tested) |

## Transmitters seen, and the two views

NXDN puts the sinc on **transmit** (sin(x)/x) and its inverse on **receive** (x/sin(x)), the reverse of P25 C4FM: do not
copy `p25.py`'s pair. The analyser reads each key-up through two receive views at the rate's symbol clock:

- the **spec** view (root-raised cosine alpha 0.2 times x/sin(x)): the headline. `outer_hz`, `inner_hz`, `eye_snr_db`
  and `eye_open`, and the deviation against the nominal, are always this view's, so an off-spec radio is never hidden.
- a **plain RRC** view (root-raised cosine alpha 0.2 alone): `plain_rrc_outer_hz`, `plain_rrc_inner_hz`,
  `plain_rrc_eye_snr_db`, `plain_rrc_eye_open`.

Frames are sliced and decoded through whichever view has the more open eye (a difference under 0.03 of eye opening is a
tie: the one with more frames, then the spec view); a view that finds frame sync beats one that does not.
`nxdn_decode_view` says which one. `nxdn_shaping` says which shape the transmitter matches, from the more open eye:
`spec`, or `plain_rrc` (off spec, with a note); it is absent when neither eye is open enough (6 dB) to tell. The card
shows it as "Transmit shaping: spec shaping" or "plain RRC (off spec)", the decoding view and the plain view's figures.

| Radio | Rate | Shape | Spec view | Plain RRC view |
| --- | --- | --- | --- | --- |
| AT-D890UV (key-up of the owner's capture, 4 s fixture `nxdn48-d890-short`) | NXDN48 | spec | 1006 / 332 Hz (-4 %), eye SNR 18.9 dB | 871 / 281 Hz, 10.2 dB |
| DM-32UV (`nxdn96-dm32-short`) | NXDN96 | plain RRC (off spec) | 2969 / 1027 Hz (+24 %), 9.8 dB | 2562 / 861 Hz, 27.7 dB |

A transmitter that follows the spec reads about 13 % low through the plain 2400 Bd view of the `fsk4` analyser; this
analyser reads it through the NXDN receive filter.

## Known gaps

- The gate's 2400 Bd clock line is weaker on spec-shaped NXDN48 than it was on the old (wrong) pulse, so nxdn's own
  automatic detection is affected too: a clean synthetic 3-superframe spec call reads a line of 6 at 30 dB carrier SNR
  (gate: 10) and is skipped as "no clock", 16 at 35 dB; the same call sent as plain RRC reads 16 at 30 dB, and a short
  (two-superframe) spec call fails at several SNRs. The real D890 key-ups pass. A weak spec NXDN48 signal is measured
  with Analyse as NXDN (Expect). The gate is not redesigned here.
  Real D890 key-ups pass.

- Full-rate NXDN96 voice is unsupported. Calls with an unread NXDN96 voice option retain their measurements
  and signalling results.
- The gate's clock line drowns early at NXDN48: on synthetic calls an NXDN48 key-up loses it while its eye is still
  wide open (about 29 dB of eye SNR), so a weak NXDN48 signal is skipped as "no clock" rather than measured. NXDN96
  keeps its line down to a far weaker signal.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those named
  above are not decoded.
- Analysis covers the first 10 s of a key-up by default. The project can set a different cap.
- `keyups.csv` has no NXDN columns, and the Inspector header's voice badges come from `fsk4`
  only; `results.json` and project tests have every value.
