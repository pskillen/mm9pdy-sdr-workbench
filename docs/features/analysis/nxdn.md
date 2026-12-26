# nxdn: NXDN eye, frames and voice

The built-in `nxdn` analyser (key-up scope) measures an **NXDN** transmission at either rate: **NXDN48** (2400
symbols/s, a 6.25 kHz channel, nominal +-1050 Hz outer and +-350 Hz inner) or **NXDN96** (4800 symbols/s, a 12.5 kHz
channel, +-2400 and +-800 Hz). It reports the eye and levels through NXDN's standard receive filter, decodes the frames
(the radio access number, the RF channel and direction, the call's type, source and destination, the cipher type and
key ID) and estimates the bit error rate from the codes. It writes AMBE+2 voice frames from NXDN48 and half-rate
NXDN96 calls and hands them to your own NXDN voice decoder when you set one. The code is
`src/workbench/analysis/builtins/nxdn.py` and
`src/workbench/dsp/nxdn.py`; the analyser's page in the Catalog (`builtins/nxdn.md`) lists every value.

**Every reported figure comes from the standard receive filter.** This is a bench test tool: a transmitter is judged
against the standard, never through whichever filter happens to suit it. A plain RRC filter is read beside the
standard one as a labelled comparison only ([the two views](#transmitters-seen-and-the-two-views)).

In Detect it runs on every key-up beside the other analysers. Its gate needs a 2400 or 4800 Bd symbol clock line, then two NXDN
frame sync words a whole number of frames apart and a frame whose LICH passes, so voice, M17, DMR, P25, a carrier
and noise get no result. They are listed with the reason under `skipped` in the revision's `nxdn.json`: "no 2400 or
4800 Bd symbol clock" or "no NXDN frame sync". A key-up that passes the generic `fsk4` gate also gets an `fsk4` result: `fsk4` measures any 4-level
signal at 4800 Bd or 2400 Bd (NXDN48 at 2400, with the α 0.2 receive filter and the nominal ±1050 / ±350 Hz). A weak
NXDN48 key-up does not pass that gate on its own, so choosing **Analyse as: NXDN** on a key-up also measures `fsk4`
in Expect, giving the Eye card at 2400 Bd next to the NXDN card.

If neither raw clock line reaches 10 times the spectrum median in Detect, the analyser repeats the clock
test through the NXDN receive filter for each rate. The filtered test takes its median within 10% of the
symbol rate because the filter removes most of the original reference band. It uses the same 10× threshold
and ±48 Hz search window. This recovers spec-shaped AT-D890UV calls at both rates. `symbol_line` still
reports the raw clock strength, which can be below 10 even on a clean decode.

In Detect this gate requires its own frame sync. Expect can return a diagnostic without sync, marked
`values.sync: false`; Off excludes the mode.

For a joined or manually selected key-up, each [RF candidate](transmission-candidates.md) gets its own clock, eye
and frame sync search. When candidate evidence is inconclusive, the analyser can search the capped prefix for
sync. The card and existing downloads describe the first confirmed over with voice, or the first confirmed over
if all are signalling.

## What a result holds

| Part | Content |
| --- | --- |
| `values` | The eye figures (with `nxdn_rate` and the rate's nominal deviations), the `nxdn_*` frame and call values, `ber_*`, the `plain_rrc_*` comparison and, with a decoder set, the `voice_*` values |
| `table` | The raw and `nxdn` views: outer, inner, ratio, eye SNR, eye opening and the four levels |
| `density` | The two eyes as 2-D histograms (96 by 80), like `fsk4`'s |
| `series` | `histogram`: the symbol values of the `nxdn` view |
| `voice_map` | Analysed bounds and ordered transmissions with RF and voice times, received and missing record counts, plain reasons and coverage runs. Present in the full result when there are transmissions to report. |
| `notes` | The view used, that every figure is the standard filter's, the two filters' signalling errors side by side, whether the transmitter looks off standard, a closed eye's reason, lost frames, BER coverage, a ciphered call, NXDN96 voice, the voice notes |

In the revision the shared `nxdn.json` keeps a light copy (values, units and notes) and `nxdn/k{n:02d}.json` the whole
result; `GET .../keyups/{n}` puts it back. The voice frames are `nxdn/{n}.frames` and `nxdn/{n}.json`
([NXDN frames file](../../reference/nxdn-frames.md)) and the decoded voice `nxdn/k{n:02d}-voice.wav` (and `.mp3`),
served by the same `GET .../revs/{rev}/voice/{n}.wav` route as M17 voice.

The Inspector shows the result as an **NXDN** card: the call line (the rate, the RAN, the call type with its
destination and source, clear, encrypted or cipher not read), the frame count with the RF channel, direction and
messages, the eye line against the rate's nominal, the comparison line (the signalling errors through the standard
filter beside those through plain RRC, whether the pulse matches the standard, and the plain RRC view's levels) and
the FEC BER, marked "read through the standard filter", then the **Decoded voice** row when a decoder ran
(Play, the level line naming AMBE+2, the WAV and MP3). When voice frames are available and no decoder is set, the card
points to the voice decoder guide. Full-rate NXDN96 gets an unsupported voice note. Under the voice row the card draws
the **two eyes** (raw, and the view through the NXDN receive filter as the headline "(matched)" eye), the figures table
(outer, inner, ratio, eye SNR and opening for both views) and the **symbol histogram**, in the same look as the Eye and
DMR cards: nominal levels dashed (±1050 / ±350 Hz at NXDN48, ±2400 / ±800 Hz at NXDN96), short yellow ticks at the
fitted levels, a caption per eye, click to enlarge. On a closed eye (`decisions_reliable` false) an **Unreliable** line
gives the analyser's reason, the fitted ticks are left out and the Outer, Inner and Ratio rows are struck through; the
eyes, histogram, opening and SNR are still drawn. Every value, the table and the notes open under it ("nxdn values");
the plots are not drawn twice. The card is the shared digital mode card, the same component the P25 card uses; each mode
supplies only its lines, matched view and nominal levels. A key-up with no frame sync stays the plain analyser card.

A key-up that only plain RRC can read gets a card headed "NXDN48 · not readable through the standard receive filter"
(or NXDN96): zero frames through the standard filter, what plain RRC found marked "comparison only" and "through plain
RRC", no IDs of its own, no FEC BER and no voice. The results list and Compare show the same heading in the Decode
cell. The standard filter's eyes are still drawn. The card says "This transmitter looks off standard" only when
`nxdn_shaping` is `plain_rrc`, not merely because the key-up was unread.

A revision analysed by nxdn 1.4.0 or earlier still opens. Its card keeps the older line ("decoded through plain RRC
view"), and when that revision read its frames through plain RRC the card adds that its frames, error estimate, IDs
and voice came through plain RRC, with the FEC BER marked "read through plain RRC, not the standard filter".
Analyse the run again for the standard figures. In [Compare](../results-review/compare.md) an NXDN side stored before
2.0.0 shows its BER under "BER est. (NXDN filter not recorded: re-analyse)" with no difference, because its summary
never said which filter the figure used; its Voice RMS and Under 300 Hz rows give no difference either. In the
results list its Decode cell ends "filter not recorded: re-analyse".

The CSV of such a revision (written again whenever a verdict is set) puts each figure under the filter it was read
through. The older result says which in `nxdn_decode_view`. Read through plain RRC: the frames, SACCH passes and BER
go in the `nxdn_plain_rrc_*` columns and `nxdn_frames`, `nxdn_frames_expected` and `nxdn_ber_*` are empty. Read
through the standard filter (`spec`): they stay in the standard columns. No view recorded: those standard cells are
empty. `nxdn_standard_read` is empty in all three, and the eye columns were always the standard filter's.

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

- the **standard** view (root-raised cosine alpha 0.2 times x/sin(x); `spec` in the stored names): the one every
  reported figure comes from. `outer_hz`, `inner_hz`, `eye_snr_db` and `eye_open`, the deviation against the nominal,
  the frame and CRC counts, the RAN, call and IDs, `ber_*`, the frames file and the voice are all read through it, so
  an off-standard radio is never hidden or flattered.
- a **plain RRC** view (root-raised cosine alpha 0.2 alone), as a comparison only: `plain_rrc_outer_hz`,
  `plain_rrc_inner_hz`, `plain_rrc_eye_snr_db`, `plain_rrc_eye_open` for its eye, and what it decodes:
  `plain_rrc_frames`, `plain_rrc_frames_expected`, `plain_rrc_sacch_ok`, `plain_rrc_facch1_ok`, `plain_rrc_ber_est`,
  `plain_rrc_ber_errors`, `plain_rrc_ber_bits`, `plain_rrc_ran`, `plain_rrc_src` and `plain_rrc_dst`.

`nxdn_standard_read` is true when the standard filter read the frames. When it finds none and plain RRC does, the
key-up is still identified as NXDN (`sync` true) with `nxdn_standard_read` false: the standard counts are zero, there
is no `ber_*`, RAN, call or ID, and no frames file or voice is written. Only two decisions may use either filter,
because they decide whether to measure and never what is reported: the symbol clock test, and accepting a key-up
whose clock line was too weak (it needs voice frames and a SACCH that passed its CRC).

The closer pulse match is recorded in `nxdn_shaping` only when the better eye reaches 6 dB and .2 opening and the
margin (`nxdn_eye_margin`) exceeds .03. Otherwise the card reports uncertainty. `plain_rrc` there means the
transmitter looks off standard. The rule is shared with the generic 2400 Bd eye (`analysis/pulse.py`).
The [D890 case study](d890-signalling.md) explains the per-channel disagreement counts and
CRC exclusions. The [CSV export](../../reference/export.md) includes the rate, the NXDN eye, the frame counts, the
BER through the standard filter and the plain RRC comparison.

Up to nxdn 1.4.0 the frames were decoded through whichever view had the more open eye, and `nxdn_decode_view` said
which. A plain RRC transmitter then reported plain RRC's error count: 0 where the standard filter reads about 1 %.
A stored revision keeps what it measured and the card labels it.

| Radio | Rate | Shape | Standard view (reported) | Plain RRC view (comparison) |
| --- | --- | --- | --- | --- |
| AT-D890UV (key-up of the owner's capture, 4 s fixture `nxdn48-d890-short`) | NXDN48 | standard | 1006 / 332 Hz (-4 %), eye SNR 18.9 dB, 0 errors of 4208 bits | 871 / 281 Hz, 10.2 dB, 0 errors |
| DM-32UV (`nxdn96-dm32-short`) | NXDN96 | plain RRC (off standard) | 2969 / 1027 Hz (+24 %), 9.8 dB, 0 errors of 5016 bits | 2562 / 861 Hz, 27.7 dB, 0 errors |
| DM-32UV, five NXDN48 key-ups of one bench capture | NXDN48 | plain RRC (off standard) | 87, 59, 54, 55 and 127 errors (0.83 to 1.14 %); every frame found | 0 errors on all five |
| The same capture, five NXDN96 key-ups | NXDN96 | plain RRC (off standard) | 0, 0, 1, 0 and 0 errors | 0 errors on all five |

At NXDN48 the plain RRC pulse costs real signalling errors through the standard filter; at NXDN96 the same radio's
eye stays open enough to read cleanly. Frame counts and CRC passes were the same through both filters on all ten.

A transmitter that follows the spec reads about 13 % low through the plain 2400 Bd view of the `fsk4` analyser; this
analyser reads it through the NXDN receive filter.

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

- Full-rate NXDN96 voice is unsupported. Calls with an unread NXDN96 voice option retain their measurements
  and signalling results.
- Trunking control channels (RCCH), UDCH and FACCH2 data and the call-type and cipher code points beyond those named
  above are not decoded.
- Analysis covers the first 10 s of a key-up by default. The project can set a different cap.
- The Inspector header’s voice badges come from `fsk4` only.
- Without a readable boundary or enough continuous four-level signal, an edge stays unknown. Loss beyond
  the supported span cannot be measured. A full share then applies only to the observed span.
- Another four-level transmission straight after a call whose release was not read can count as lost NXDN frames,
  when almost no gap separates them and its symbols line up with the call's clock. The end still reads unknown.
- A revision stored before nxdn 2.0.0 keeps its figures until the run is analysed again. The card and the CSV
  label them from the result's `nxdn_decode_view`. The summary does not record the filter, so the results list and
  Compare can only say "filter not recorded: re-analyse".
