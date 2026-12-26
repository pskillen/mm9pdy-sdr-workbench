# dpmr: dPMR eye, frames, IDs and voice

The built-in `dpmr` analyser (key-up scope) measures a **dPMR** direct voice transmission: dPMR446 and Mode 1, 2400
symbols/s 4FSK in a 6.25 kHz channel, nominal +-1050 Hz outer and +-350 Hz inner. It reports the eye and levels
through the standard receive filter, reads the frames through that same filter (the colour code, the called and own IDs, the call mode and
format), estimates the bit error rate from the signalling and writes the AMBE+2 voice frames, which it hands to your
own voice decoder when you set one. The code is `src/workbench/analysis/builtins/dpmr.py` and
`src/workbench/dsp/dpmr.py`; the analyser's page in the Catalog (`builtins/dpmr.md`) lists every value.

In Detect it runs on every key-up beside the other analysers. Its gate needs a 2400 Bd symbol clock, then dPMR frame
sync on the 192-symbol frame grid and at least one header or control channel block whose CRC passes. NXDN48 has the
same clock and the same frame length, and gets no result: its sync words and checks do not fit. Voice, DMR, M17, P25,
2FSK data, a carrier and noise get none either. They are listed with the reason under `skipped` in the revision's
`dpmr.json`: "no 2400 Bd symbol clock" or "no dPMR frame sync". The [NXDN](nxdn.md) analyser in turn finds no NXDN
frame sync on a dPMR key-up.

If the raw clock line does not reach 10 times the spectrum median, the analyser repeats the clock test through the
standard receive filter and through a plain RRC filter, each against the median within 10 % of 2400 Hz. A
standard-shaped transmitter under speech often needs this: on one real DM-32UV key-up the raw line reads 5.7, and
every frame still decodes. `symbol_line` still reports the raw strength, which can be below 10 on a clean decode.

A key-up that passes the generic `fsk4` gate also gets an `fsk4` result (the Eye card at 2400 Bd, labelled
"NXDN48/dPMR"). Choosing **Analyse as: dpmr** on a key-up also measures `fsk4` in Expect. In Detect the gate requires
frame sync; Expect can return a diagnostic without sync, marked `values.sync: false`; Off excludes the mode.

For a joined or manually selected key-up, each [RF candidate](transmission-candidates.md) gets its own clock, eye and
frame search. The card and the usual downloads describe the first confirmed over with voice.

## What a result holds

| Part | Content |
| --- | --- |
| `values` | The eye figures and nominal deviations, the two views' figures, the `dpmr_*` frame, colour code and call values, `ber_*` and, with a decoder set, the `voice_*` values |
| `table` | The raw and `dpmr` views: outer, inner, ratio, eye SNR, eye opening and the four levels |
| `density` | The two eyes as 2-D histograms, like `fsk4`'s |
| `series` | `histogram`: the symbol values of the `dpmr` view |
| `voice_map` | Analysed bounds and ordered transmissions with RF and voice times, received and missing record counts, plain reasons and coverage runs |
| `notes` | The view used, the standard filter's errors beside plain RRC's, a closed eye's reason, lost frames, BER coverage, a call that is not plain voice, the voice notes |

In the revision the shared `dpmr.json` keeps a light copy (values, units and notes) and `dpmr/k{n:02d}.json` the whole
result; `GET .../keyups/{n}` puts it back. The voice frames are `dpmr/{n}.frames` and `dpmr/{n}.json`
([dPMR frames file](../../reference/dpmr-frames.md)) and the decoded voice `dpmr/k{n:02d}-voice.wav` (and `.mp3`),
served by the same `GET .../revs/{rev}/voice/{n}.wav` route as M17 voice.

The results list and Compare show the key-up as "dPMR · CC 1 · voice · to Common ID 1 from Common ID 1", with only
what was read. The Inspector shows a **dPMR** card: the call line (the colour code with its number and group, the
mode and format, "to" the called ID and "from" the own ID, each as the spec reads it with the raw value in brackets),
the frames line (frames found and expected, control channels, header and end blocks that passed, where the IDs came
from), the eye line against the nominal, the line comparing the standard filter's errors with plain RRC's and the FEC BER, then the **Decoded voice** row when
a decoder ran. When voice frames are available and no decoder is set, the card points to the voice decoder guide.
Under that it draws the two eyes (raw, and the standard receive filter as the "(matched)" headline), the figures table
and the symbol histogram, in the shared digital mode card that NXDN and P25 use. Every value, the table and the notes
open under it ("dpmr values").

**Frames expected** run from the slot after the header to the slot before the end frame, so frames lost at the start
or end of a call count as lost, show in `dpmr_frame_share` and are erasures in the frames file, like frames lost in
the middle. When the header or the end frame was not read (`dpmr_start_known`, `dpmr_end_known` false), nothing fixes
that edge: the count starts or stops at the first or last frame found, the card says "Frames 25 of at least 25 (start
of the call not known)" and a note says frames lost there cannot be counted.

## The two receive filters

dPMR specifies the transmit pulse NXDN uses: a root-raised cosine (alpha 0.2) times sin(x)/x, with x/sin(x) on
receive (ETSI TS 102 490 clause 12.2.2.2). Not every radio sends it. The analyser reads each key-up through two
receive views:

- the **standard** view (root-raised cosine alpha 0.2 times x/sin(x)): the headline. `outer_hz`, `inner_hz`,
  `eye_snr_db`, `eye_open` and the deviation against the nominal are always this view's, so an off-standard radio
  shows its off-standard numbers.
- a **plain RRC** view (the root-raised cosine alone): `plain_rrc_outer_hz`, `plain_rrc_inner_hz`,
  `plain_rrc_eye_snr_db`, `plain_rrc_eye_open`.

**Everything the result reports is read through the standard filter**: frame counts, checks, the colour code, the
IDs, the error estimate, the frames file and the decoded voice. The workbench is a bench test tool, so it reports what
a receiver built to the standard would read and never the better-looking of two filters. The plain RRC reading is a
**comparison only**: its frames, CRC passes, errors, colour code and IDs are in `plain_rrc_*` values, and the card and
notes put the two side by side, for example "Signalling errors 0.55 % through the standard filter, 0.00 % through
plain RRC · this transmitter looks off standard (plain RRC pulse)". `dpmr_shaping` is `plain_rrc` when the plain RRC
eye is the more open one by a clear margin. Two receive filters cannot identify a transmit shape conclusively: read it
as a pointer.

If the standard filter finds no frame that passes its checks and plain RRC does, the key-up is still identified as
dPMR, and the result says plainly that it could not be read through the standard filter (`dpmr_standard_read` false;
the list shows "dPMR · not readable through the standard receive filter"). The standard counts stay zero, there is no
error estimate, no ID and no audio, and anything the card shows from plain RRC is labelled "through plain RRC". No
radio seen so far does this. The clock test and this identification are the only places either filter may decide
something, and what they decide is only whether to measure.

| Radio | Shape | Standard view (what is reported) | Plain RRC view (comparison) | Signalling errors, standard | Signalling errors, plain RRC |
| --- | --- | --- | --- | --- | --- |
| Baofeng DM-1701, RadioFoundry firmware (7 key-ups; fixture `dpmr-dm1701-short`) | plain RRC (off standard) | 1158 to 1180 Hz outer (+10 to +12 %), eye opening 0.16 to 0.19, eye SNR 8 to 9 dB | 988 to 991 Hz outer, opening 0.65 to 0.68, 16.5 to 17 dB | 164 of 28200 bits (0.58 %; 0.48 to 0.65 % per key-up) | 0 of 28200 |
| Baofeng DM-32UV, RadioFoundry firmware (12 key-ups; fixtures `dpmr-dm32-short`, `dpmr-dm32-weak-clock`) | standard, with transmit noise | 1051 to 1056 Hz outer (+0.1 to +0.5 %), opening 0.36 to 0.44, 12.4 to 13.1 dB | 917 to 927 Hz outer, opening 0.16 to 0.20, 8.4 to 8.6 dB | 6 of 77088 bits (0.01 %; 0 to 2 per key-up) | 151 of 77088 (0.20 %) |

Every frame of all 19 key-ups was found through the standard filter and every header, end and control channel check
passed, so the IDs and the voice of the DM-1701 are read too. On the fixture cut all 15 of its errors sit in the
colour code words, which have no check of their own. The voice decoder corrected at most 0.02 bit errors a frame on
either radio.

The generic [`fsk4`](fsk4.md) eye of a 2400 Bd key-up is judged against the same standard filter (its `shaped_`
values, see [pulse checks](pulse-checks.md)), so its headline and this analyser's agree; `fsk4`'s unprefixed values
are its plain RRC view, where a transmitter that follows the standard reads about 13 % low.

## Colour code and IDs

The **colour code** (channel code) is 24 bits sent in place of the frame sync in every second payload frame. The
analyser takes the nearest of the 64 defined codes, within 3 bits, by majority over the frames, and reports its hex
value, its number and its group: on dPMR446, numbers 1 to 16 are group A (Initial Services) and 48 to 63 group B
(Configured Services). `577577` is number 1, group A, the code of the first dPMR446 channel.

The **called ID** and **own ID** are 24 bits each. A header carries both; the control channel of each payload frame
carries half of one, so a call whose header was missed still gives both after a superframe of four frames. Each is
shown as the spec reads it and as the raw value:

| Reading | When | Example |
| --- | --- | --- |
| Common ID (`isf`) | A group A colour code and the low 16 bits all ones: Initial Services addressing, where the top 8 bits are the Common ID (255 is the all call) | `0x01FFFF` is "Common ID 1" |
| Dialled digits (`dialled`) | Any other ID up to `0xDF6767`: seven dialled characters, 0 to 9 and `*` as a talkgroup wildcard | `0x1B91FD` is "1234567" |
| Unknown | Anything else | The raw value only |

A radio left on its defaults sends `0x01FFFF` for both IDs: Common ID 1, which every Initial Services radio on that
Common ID answers. The two radios in the table above both do.

A value whose CRC failed is never shown as read. An ID that no passing block carried is "ID not read" on the card and
absent from the values, the list, Compare and the export.

## Voice

Each payload frame of a voice call carries four 72-bit AMBE+2 frames of 20 ms. dPMR does not scramble them, so the
analyser writes them as the standard filter read them, as they are on air, to `dpmr/{n}.frames`; a lost payload frame gives four erasures. The workbench
has no AMBE+2 decoder: when the owner sets one in the workbench config (`decoders.dpmr`, the same shape as
`decoders.dmr`, and a decoder that reads the DMR frames file reads this one; see
[Voice decoder](../../guide/voice-decoder.md)), the analysis runs it for each over eligible for voice decode and reads
the returned WAV like M17 voice, with `voice_codec` 2450 (AMBE+2). With no decoder set, the voice map's reason is "No
dPMR voice decoder is configured."

Voice is handed to the decoder only when the call reads as plain voice:

- A **data** call (data type 1, data type 2 or packet data) has no voice and no frames file.
- In a "voice + appended data" call, a frame that carries data is an erasure.
- dPMR has no cipher flag. A call whose **version** field is not 0 is not marked as standard content, and that field
  is where a maker's scrambling or encryption sits: its frames file is written, with a note, but never handed to the
  decoder, and with a decoder set `voice_decoded` is false with the reason.

The file covers every expected frame slot, so frames lost at the start or end of a call are erasures too when the
header or the end frame fixed that edge.

`voice_t0_s` gives the capture time of WAV sample zero: the first expected payload frame's start plus 20 ms. A joined
span uses the capture-timed listen WAV when any over is playable.

## The spec constants and how they were checked

The decoder is written from ETSI TS 102 490 V1.9.1 (dPMR446) and, for the channel code table and the dialled-digit
rule, TS 102 658 V2.6.1. The tests build their calls with an independent encoder written from the same clauses
(`tests/reference_dpmr.py`: a generator matrix, long division and matrix interleave where the decoder uses tables).

| Constant | Check |
| --- | --- |
| Frame sync FS1 `57FF5F75D577`, FS2 `5FF77D`, FS3 `7DDFF5` (clauses 6.1.1 to 6.1.3), the bit pair to symbol map (clause 7.1) | Found on every key-up of two real radios |
| Payload frame: 24 bits of FS2 or colour code, 72 of control channel, 4 x 72 of voice; header and end frame layouts (clauses 5.1 to 5.3) | Two real radios decode with every frame on the grid |
| Scrambler x^9 + x^5 + 1 preset to ones, restarted for each coded block, including each 36-bit half of the end frame (clause 7.4) | The CRCs pass on two real radios only with this; equal to the independent encoder (tested). The spec disagrees with itself on the end frame: clause 7.8 scrambles its 72 bits as one block, clause 9 and Figure 11 each 36-bit half. The analyser follows the second, which both radios send. Both run RadioFoundry firmware, so they may be one implementation: a radio from another maker could follow clause 7.8, and its end frame would then not be read |
| Shortened Hamming (12,8), the 12 by 6 and 12 by 10 interleaves (clauses 7.3 and 7.5) | Equal to the independent encoder (tested); the CRCs pass on real radios |
| CRC-7 x^7 + x^3 + 1 and CRC-8 x^8 + x^2 + x + 1, register zero at the start (clause 7.2) | Every control channel, header and end block of 19 real key-ups passes |
| The 64 channel codes (TS 102 658 Table 6.1) and groups A and B (TS 102 490 clause 8.1.2) | The two specs' tables agree with each other; one code (number 1) seen on air |
| Initial Services addressing (clause 8.1.1) | `0x01FFFF` seen on air from both radios |
| The B2 dialled-digit rule (TS 102 658 annex A, clause A.2.1.1.6.1, Tables A.2 to A.4) | The spec's own examples reproduce (tested); not seen on air |
| Call mode, format and version code points (clauses 5.7, 5.8 and 5.16) | Voice, peer-to-peer and version 0 seen on air; the others are from the spec only |

## Known gaps

- **Direct radio-to-radio voice only.** Repeater and trunked operation (TS 102 658 Modes 2 and 3) are not decoded.
- **Data is not decoded**: the payload of data type 1 and 2 calls, slow data in the control channel, packet data
  (frame sync FS4) and acknowledgement frames. A data call is named as one and nothing more.
- **Encrypted or scrambled calls** are recognised only by a version field that is not 0. A radio that scrambles voice
  and still sends version 0 looks like clear voice and is handed to the decoder. No call is ever descrambled.
- Checked on air against two radios, both on colour code 1 with Common ID 1. Group B colour codes and dialled IDs
  are tested against the spec's tables and examples only.
- **A very short call can be missed.** A call of one superframe (four frames, 0.42 s) is skipped about half the time
  as "no 2400 Bd symbol clock"; two superframes (0.74 s) and longer are read.
- **The end frame is the last readable thing in a call.** Five colour codes are within the sync tolerance of the end
  sync word, so a slot that looks like an end frame is taken as one only when no readable frame follows it. A call
  on one of those codes whose real end frame was damaged or cut off can have its last frame taken for the end: in
  tests, 0.4 to 1.1 % of such calls. That call then reads as complete, one frame short (`dpmr_end_known` true, no
  warning). The other 59 codes, colour code 1 included, do not do this.
- **Two calls in one key-up on the same frame grid read as one call.** If a second call starts an exact multiple of
  192 symbols after the first, with no gap long enough to split the key-up, its frames are counted with the first
  call's and its voice is shown under the first caller's IDs. The first call's end frame is passed over, because
  readable frames follow it. A second call off the grid is ignored without a note.
- **The BER is a lower bound once any block fails its CRC**: failed blocks and lost frames are outside it.
- Analysis covers the first 10 s of a key-up by default. The project can set a different cap.
- The Inspector header's voice badges come from `fsk4` only.
