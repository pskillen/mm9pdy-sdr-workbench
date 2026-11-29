# Checking a 4FSK or M17 transmitter

How to read the **Eye** card for a radio sending 4-level FSK at 4800 symbols/s (M17 and the like). The card's
details are in [the eye card](../features/results-review/eye-panel.md); this page is the bench routine.

## Record

1. Set the frequency, a sample rate of **240 kS/s** and a gain that keeps **clip under 1 %** (the band shows CLIP).
2. Start a free run (or a run from your project; set the project's `analysers.fsk4.options.protocol` to `m17` if you
   want the preamble compared with M17's nominal levels).
3. Key each burst as **its own key press**, at least half a second apart: a full transmission, then the next at
   another power, then a preamble-only press. Each press becomes its own key-up.
4. Stop, and press **Show** on the "Results updated" notice.

## Read the list

Each row of a 4-level FSK key-up has an **Eye** figure: "±2402 / ±803 · 0.98" is the matched outer and inner
deviation in hertz and the eye opening (1 is wide open, under about 0.3 is poor). A preamble-only key-up reads
"pre 2412". The Decode cell shows the M17 callsigns, "M17 MM9PDY → @ALL · LSF ok", when the decoder got the link
setup frame through. On a phone the Eye column is hidden; the callsigns stay.

## Open a key-up

Tap a row. Under the lanes and the decode panel is the **Eye** card.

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
[reading results](agents-reading-results.md#reading-an-m17-key-ups-voice)), the 8 kHz WAV is in the revision's `fsk4/`
folder (and an MP3 beside it when the LAME library is installed), and a project can warn on them
([writing a project](writing-a-project.md#tests)). The Eye card has a **Decoded voice** row under the M17 lines: press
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
