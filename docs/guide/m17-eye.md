# Checking a 4FSK, M17 or DMR transmitter

How to read the **Eye**, **M17** and **DMR** cards for a radio sending 4-level FSK at 4800 symbols/s (M17, DMR and the like). The card's
details are in [the eye card](../features/results-review/eye-panel.md); this page is the bench routine. A DMR radio
has [its own section](#checking-a-dmr-transmitter) at the end.

## Record

1. Set the frequency, a sample rate of **240 kS/s** and a gain that keeps **clip under 1 %** (the band shows CLIP).
2. Start a free run (or a run from your project; add `analysers.m17` to the project if you
   want the preamble compared with M17's nominal levels).
3. Key each burst as **its own key press**, at least half a second apart: a full transmission, then the next at
   another power, then a preamble-only press. Each press becomes its own key-up.
4. Stop, and press **Show** on the "Results updated" notice.

## Read the list

Each row of a 4-level FSK key-up has an **Eye** figure: "±2402 / ±803 · 0.98" is the matched outer and inner
deviation in hertz and the eye opening (1 is wide open, under about 0.3 is poor). A preamble-only key-up reads
"pre 2412". The Decode cell shows the M17 callsigns, "M17 MM9PDY → @ALL · LSF ok", when the decoder got the link
setup frame through, or a DMR key-up's call, "DMR 2357910 → TG 9 · CC 1" (green when the link control passed its
check). On a phone the Eye column is hidden; the callsigns stay.

## Open a key-up

Tap a row. For an M17 transmission, the **M17** card under the lanes and decode panel shows the mode readings.
The generic **Eye** card shows the four-level FSK measurements.

- **Read the matched figures.** Outer and inner are read through the M17 receive filter (the middle eye, **RRC α
  0.5**), scaled so an ideal M17 signal reads **±2400 / ±800 Hz**, with a ratio of 0.333. The raw eye reads higher
  (about ±2576) because the filter's pulse overshoots between symbols; that is not the radio being over-deviated.
  "vs M17 nominal" gives the matched figures' difference as a percentage.
- **Opening** tells you how clean the symbols are. The three eyes show it: four clear levels with open "eyes" between
  them is good. Dashed lines are where the levels should be; yellow ticks at the right are where this signal's
  levels are.
- **Callsigns and BER.** "M17 · MM9PDY → @ALL · LSF CRC ok" is the link setup frame decoded. The frame count against
  the expected shows whether it got everything. The bit error estimate is counted from the bits the decoder
  corrected, so frames it could not decode are left out: a poor link reads low, so look at the frame count too.
- **A closed eye is flagged.** When the eyes are shut (the card says "Unreliable" and the reason) the symbols the
  analyser decided are too often wrong. The fitted outer and inner levels and the ratio are struck through and H(f) is
  greyed and hatched: none of them is a measurement then. Open the eye first (a flatter audio path, more signal,
  a lower clip share) before you read them.
- **Droop (H(f)).** The response plot shows how the radio's FM path treats frequencies, in dB against 1 kHz. Flat
  from about 300 Hz to 2.4 kHz is a clean path; a fall at the ends is the path rolling off. Faint parts of the line
  are where the measurement is not trustworthy. H(f) is measured against ideal M17 filtering, so a transmitter that
  shapes its symbols differently shows that shaping here too.
- **Raw wider than matched.** If the card says the raw eye opens wider than the matched one, this transmitter may be
  shaping its symbols for a plain discriminator rather than M17's filter. It is an observation, not a fault.

Step through the key-ups with the arrows: the outer level should follow each burst's amplitude while the ratio stays
near 0.333. **Compare with…** puts two key-ups side by side; the eye rows have a B − A column.

## Is the voice healthy?

The eye and the bit errors say nothing about how the voice sounds: a radio can transmit perfect symbols that carry
quiet, bass-only speech. For a key-up with an M17 voice the workbench decodes the speech and reads four values
(loudness, bass share, and two read from the Codec 2 frames), and flags **quiet** (under -36 dBFS), **bass-heavy**
(over 70 % under 300 Hz) and **silent** speech as warnings. They are in `results.json` and `keyups.csv` (see
[reading results](agents-reading-results.md#reading-an-m17-key-ups-voice)), the 8 kHz WAV is in the revision's `m17/`
folder (and an MP3 beside it when the LAME library is installed), and a project can warn on them
([writing a project](writing-a-project.md#tests)). The M17 card has a **Decoded voice** row under the M17 lines: press
**Play** to listen, read the level line (loudness, share under 300 Hz, Codec 2 energy), and save the **WAV** or **MP3**.
A **quiet voice**, **bass-heavy voice** or **silent voice** badge (amber: a warning, not a failure) also shows on the
card, in the Inspector header and in the results list, with a sentence on what it usually points at. Without the
system Codec 2 library the row says the voice was not decoded and the rest of the card is unchanged; without the LAME
library the MP3 button is disabled and says why.

## The preamble (T5 rule)

A key-up that is only the M17 preamble shows **Preamble** mode: no eyes, three figures and the rule below.

> **Preamble (or a steady 2400 Hz tone).** Read the outer deviation from **RMS** or **Matched**. A correct ±2400 Hz M17
> preamble peaks near ±3.4 kHz raw (√2 × 2400), so a raw peak of about 3.4 kHz is right, not 40 % high.

## On a phone

The same card, one eye at a time: tap **Raw**, **α 0.5** or **α 0.2** to change it. The figures, histogram and H(f)
stack under it.

## If there is no Eye card

Only key-ups with a 4800 symbol/s clock get one. A voice or 2-FSK key-up, a two-level signal or a very short key-up
has none, and its Eye column reads "—".

## Checking a DMR transmitter

A direct-mode DMR radio sends **bursts** of 27.5 ms, 60 ms apart, with the carrier off between them. The workbench
lets such a key-up in by its SYNC patterns, decodes it and measures the eyes over the bursts only. Record as above
(240 kS/s, clip under 1 %), key one over per press, and let sync select DMR automatically. Add `analysers.dmr` to measure a valid clock without sync.
Open the key-up and read the **DMR** card, whose mode chip says "4FSK 4800 Bd · DMR bursts":

- **The DMR block** starts with the call: "DMR · MS sourced · CC 1 · group call 2357910 →
  TG 9 · LC header ok" says which SYNC family (MS sourced, BS sourced, TDMA direct slot 1 or 2), the colour code and the
  IDs, and where they came from: **LC header ok** or **LC terminator ok** (the link control passed its Reed-Solomon
  check), **from the embedded LC** (a late entry: no header was heard, so the IDs come from the control data spread
  through the voice bursts), or **LC check failed**. A data-only key-up reads "no voice call: CSBK 2".
- **Bursts** "25 of ~25 in 60 ms frames, 49 % on air" is how many bursts decoded against how many the key-up's length
  allows. Fewer than expected are bursts the decoder could not read, which are speech lost at a receiver. A continuous
  key-up (a burst every 30 ms) says "30 ms frames".
- **FEC BER** is counted from the bits the error correction fixed, over only the parts of a burst the public DMR
  specification protects: the SYNC, slot type, payload of a data burst, EMB and embedded LC. The 216 vocoder bits of
  each voice burst are not counted, so it is **a lower bound**: a burst that failed outright leaves no trace. Read it
  with the burst count. A clean bench link corrects almost nothing; a few per cent is a poor one.
- **Voice** is not decoded by the workbench: "DMR voice is AMBE+2, which the workbench does not decode". The key-up's
  voice frames are written undecoded (see [DMR frames file](../reference/dmr-frames.md)). If you have set up
  [your own decoder](voice-decoder.md), the card shows the Decoded voice row instead, as for M17.
- **The eyes** are measured over the 132 symbols of each burst, so the gaps leave no smear, and the headline is **RRC α
  0.2**, DMR's receive filter: an ideal DMR signal reads **±1944 / ±648 Hz** there, and "vs DMR nominal" gives the
  difference. The carrier line reads "symbol clock 4799.972 Hz (from the SYNC train)". H(f) is not measured on bursts.

**Silent against speech.** Key one over without speaking and one speaking, then press **Compare with…**. On the owner's
DM-32UV test slices the silent over reads a BER of 1.21 % and the speech over 2.11 %, with the eye opening falling
from 0.14 to 0.08: a transmitter whose modulation suffers when the microphone is live. The peak and RMS deviation rows
are over the bursts only, which is what makes that comparison meaningful.

**Test lines for a DMR project** (see [writing a project](writing-a-project.md#grading-dmr)):

```json
{"id": "dmr-sync", "kind": "threshold", "pass": "dmr.dmr_sync_found == true",
 "why": "No DMR sync: the radio is not sending DMR, or the signal is too poor to read"},
{"id": "low-ber", "kind": "threshold", "pass": "dmr.ber_est <= 0.01", "warn": "dmr.ber_est <= 0.05",
 "why": "Bits corrected in the sync, slot type, LC and EMB (not the voice); a clean bench link corrects almost nothing"},
{"id": "colour-code", "kind": "threshold", "pass": "dmr.dmr_colour_code == 1",
 "why": "The channel is set to colour code 1"}
```

Screenshots: `scripts/demo_shot.py eye-dmr --out <dir>` takes the card on a slice of that DM-32UV speech over
(desktop light and dark, phone).

For old project settings and stored Eye cards, see [DMR and M17 migration](../features/analysis/mode-migration.md).
