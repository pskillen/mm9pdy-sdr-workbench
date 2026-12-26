# DMR analysis

The built-in `dmr` analyser measures a DMR key-up and supplies the Inspector's **DMR** card.
Automatic runs require at least two SYNC patterns on a common 30 ms grid. That grid can satisfy
the gate on TDMA bursts whose gaps obscure the 4800 Bd clock. Set `analysers.dmr.mode` to `expect` or request a
named re-run for diagnostics before sync is found.

The headline [eye measurements](fsk4.md) are from the α 0.2 view, with nominal ±1944 / ±648 Hz.
The result is stored in `dmr.json`, with figures in `dmr/kNN.json`. On separable voice bursts the
revision also stores [AMBE+2 frames](../../reference/dmr-frames.md). If a decoder is configured,
the **Decoded voice** row plays the 8 kHz mono WAV and offers the WAV and MP3 made at analysis time.
See [grading DMR](../../guide/writing-a-project.md#grading-dmr) for project expressions.

`voice_t0_s` gives the capture time of WAV sample zero at the start of the first retained A burst. The
Inspector uses that origin for a single over.
A joined span uses the capture-timed listen WAV when any over is playable. The card plays the primary WAV.

Each confirmed over has its own slot grid. The analyser uses RF candidate boundaries and checked voice headers
and terminators to separate calls. A fade between voice syncs on the same superframe cadence can stay within one
over, with erasures in their original positions. The full result's `voice_map` records each over's first A burst,
frame counts and coverage on the capture clock. The card and existing downloads describe the first confirmed
over with voice, or the first confirmed over if all are signalling. A configured decoder runs separately on each
over with extractable frames.

## Burst measurements and signalling

`dsp/dmr.py` decodes direct-mode and continuous DMR from ETSI TS 102 361-1 and -2:

- **SYNC search.** The 24-symbol pattern of each of the nine SYNCs of Table 9.2 is correlated, normalised, with the
  symbol stream of an RRC alpha 0.2 filter (DMR's receive filter) at every one of the 40 sample phases. The strongest
  hit in each over anchors a 30 ms slot grid (144 symbols); a line through every hit's position against its slot number follows a
  clock that is not exactly 4800 Bd, and a hit more than 2 symbols off the grid is dropped, so a SYNC-like run inside
  vocoder bits cannot make a burst. A voice SYNC is burst A; B to F follow at the burst period (60 ms direct, 30 ms
  continuous) and are kept when their EMB is within distance 2 of a QR(16,7,6) codeword and carries the over's colour code.
- **Each burst.** A phase fit of plus or minus 3 samples, levels (gain and DC) from the burst's own SYNC (or the
  nearest one for B to F), decisions at 0 and plus or minus 2/3 of the outer level. A data burst's slot type is read by
  Golay(20,8) (colour code, Data Type); its BPTC(196,96) payload is iterated over its Hamming rows and columns, then
  a voice LC header or terminator is checked by RS(12,9) under its Table B.21 mask, and a CSBK, PI header or data
  header by CRC-CCITT under its mask. The embedded LC of B to E is Hamming(16,11,4) rows, a column parity and the
  five-bit checksum.
- **SYNC timing for BER.** DMR 1.1.1 reads the 48 SYNC bits at the fitted slot clock, with gain and
  DC measured there. The decoder still searches seven phases to recover the burst. If the burst runs off
  the samples at the slot clock or the fitted gain there is nonpositive, the estimate omits those 48 bits
  and their errors. Other protected bits still count. A burst with no counted bits adds nothing to BER
  coverage. Voice, IDs and burst acceptance keep their decode timing.
  The line averages timing over the available SYNCs. With few hits it is less independent and can still
  read low. With one hit the line passes through that SYNC's own best position. BERs from before 1.1.0
  used the best per-burst SYNC fit and are not directly comparable. The interim 1.1.0 method used a noisy
  payload eye estimate. Re-analyse both runs before comparing them.
- **Identity.** The LC of the over comes from the first Reed-Solomon-good voice LC header, else a good terminator,
  else the most common checksum-good embedded group or private call; `dmr_lc_from` says which, and a note appears when
  an embedded LC and the header disagree. FLCO 0 is a group call (the destination is the talkgroup), FLCO 3 a private
  call. Talker alias and GPS blocks are counted, not read.
- **Symbol rate.** A straight line through every SYNC burst's position against its slot number gives
  `symbol_rate_hz` (4799.96 to 4799.97 on the committed 1.5 s slices, 4799.99 to 4800.00 on whole real overs): the clock line cannot find 4800 on a bursty
  key-up with speech.
- **Eyes and levels over the bursts only.** The headline eye, deviations and `eye_open` come from the **alpha 0.2**
  view, read at the decoded bursts' 132 symbol instants each: the nominal is defined through that filter (a synthetic
  over reads 1946 / 650 Hz through alpha 0.2 against 1912 / 641 through alpha 0.5). `matched_view` names the view
  and `eye_open_rrc05` keeps the other. The raw and alpha 0.5 views use the same instants, each moved up to 4 samples
  to its best fit. A bursty key-up with no SYNC falls back to the power envelope with 1.5 ms trimmed from each burst
  edge (the PA ramp), and a note says so.
- **`ber_est`** counts the SYNC, slot type, BPTC payload (when its check passed), EMB, embedded LC and a Null burst F,
  never the vocoder bits: see the sidecar for the table. It tracks the true raw bit error rate on a synthetic over
  (0.11 % against 0.11 % at 3 dB below the noise floor) and reads low on a bad link.
- **Voice frames.** The 216 vocoder bits of each voice burst are written, in three 72-bit frames, to
  `dmr/{n}.frames` with a `dmr/{n}.json` description: see the [DMR frames file](../../reference/dmr-frames.md). The
  workbench does not decode them; it can hand them to the owner's own decoder (see [Voice decoder](../../guide/voice-decoder.md)).
- **Not measured.** H(f) on a bursty key-up (a 27.5 ms burst is shorter than one 85 ms segment).

## Fixtures

| Capture | Measured |
| --- | --- |
| Synthetic DMR over (`dmr_voice(8)`, 4 s) | 50 bursts, colour code 1, group call 2357910 to 9 from the header, `ber_est` 0 of 2,832 bits, eye open 0.94 through alpha 0.2 (0.86 through alpha 0.5), outer 1946 / inner 650 Hz, `symbol_rate_hz` 4800.00 |
| Real DM-32UV DMR slices `dmr-silent-short` and `dmr-speech-short` (1.5 s of an over each) | 25 bursts (3 LC headers, 4 superframes), colour code 1, group call 2357910 to talkgroup 9; silent: eye open 0.14, `ber_est` 1.2 %; speech: eye open 0.08, `ber_est` 2.1 %; the radio's embedded LC rotation (talker alias, GPS) and non-Null burst F are in them |

Each committed DMR slice keeps 0.5 s of leading noise and the first 1.5 s of a silent or speaking over.
Both recordings came from a trial build with a poor DMR signal.

## Known gaps

- A fade and a later call can look alike when both calls share the superframe cadence and neither supplies a
  checked header or terminator.

- A DMR key-up under 0.29 s stays skipped (a lone CSBK pair is 0.23 s).
- The DMR decode is direct-mode and continuous Tier I/II only as far as the committed captures go: MS-sourced SYNCs
  from real radios, all four SYNC families and continuous mode on synthetic overs. No real capture has a private call, a
  colour code other than 1 or TDMA direct slot SYNCs, so those paths are checked against the spec and synthetic overs
  only. (The CRC-CCITT check of a CSBK passed on five real CSBK bursts of a D890 capture, which is too big to
  commit.)
- H(f) is not measured on a bursty key-up. The DMR BER excludes the vocoder bits and reads low on a bad link.
- Talker alias and GPS in the embedded LC are counted, not read.
- A superframe whose voice SYNC (burst A) is not found is 18 erasure records in the frames file even when its bursts B to F would decode: B to F are only looked for after a found A.
- A continuous DMR key-up (a burst every 30 ms) gets no frames file: two logical channels can interleave there, and a note says so.
- The workbench does not decode the DMR voice frames itself: an AMBE+2 decoder is outside it. It runs the owner's own decoder when one is set (see [Voice decoder](../../guide/voice-decoder.md)); with none set the voice is not decoded.
