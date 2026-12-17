# D890 NXDN96 signalling

The AT-D890UV round 1 recording (build f9e09d9, 17 December 2026, key-up 4)
has 123 of 123 frames, a 24.8 dB eye and 2307.8 / 771.7 Hz through the standard filter.
The 1.03% estimate comes from a repeating on-air pattern. There are two separate effects.

* **30 SACCH blocks are all zero after descrambling.** They fail CRC and contribute
  neither errors nor bits. The other 93 pass. The independent DSDcc decoder also logs
  30 SACCH CRC failures on the 48 kHz discriminator recording.
* **59 first FACCH1 halves differ in their first byte** from the duplicated second
  half. XOR masks 0x76 (44 times) and 0xA6 (15 times) account for 44 × 5 + 15 × 4 =
  280 disagreements. Workbench recovers 126 CRC-good halves after correction.
  DSDcc logs five FACCH1 CRC failures. The two decoders differ in recovery.

The denominator is 123 × (20 sync + 8 LICH filler) + 93 × 60 SACCH + 126 × 144 FACCH1
= 27,168 bits. All 280 disagreements are in first halves. Voice contributes no bits.
A second demodulation found the same bytes. Inserting just those masks and zero blocks
in an independently encoded, noiseless call reproduces 280 / 27,168 with no slicer errors.
Keeping the masks and restoring the SACCH blocks gives 280 / 28,968. Clean standard
NXDN96 gives 0 / 7248. The plain-RRC DM-32UV control gives 21 good SACCH and 22 good
FACCH1 halves, 0 / 5016. The D890 NXDN48 cut has 46 frames and zero disagreements.

This localises the cause to the transmitted signalling. The recording cannot tell whether
a firmware routine, modem or deliberate slot convention produced those bytes. Check the
SACCH boundary and first FACCH1 byte in successive prepared frames before scrambling.
The receiver retains its CRC checks and exposes the exclusions and both halves separately.

Reproduce with the D890 cuts in `tests/fixtures/iq`, `tests/test_d890_round1.py` and the
signalling controls in `tests/test_receiver_controls.py`. The external DSDcc comparison
used `dsdccx -fn -d 1 -n -i - -o -` with signed 16-bit mono samples on standard input.
