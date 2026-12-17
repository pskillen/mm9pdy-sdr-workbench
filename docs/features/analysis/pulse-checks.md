# Which four-level deviation to use

The transmitter and receive filter together set the deviation at each decision instant. Here
sinc means sin(πfT)/(πfT), T is one symbol period and RRC means root-raised cosine.
Readings below are magnitudes in Hz, outer then inner. Opening is a fraction.

## dPMR and generic 2400 Bd

[ETSI TS 102 490 V1.9.1 §12.2.2.2, figure 12b](https://www.etsi.org/deliver/etsi_ts/102400_102499/102490/01.09.01_60/ts_102490v010901p.pdf#page=55)
starts with a stepped NRZ waveform. Holding the level for T supplies a sinc factor before the
α 0.2 RRC. The complementary receiver applies RRC divided by sinc. This is also the pair in
[NXDN TS 1-A §§3.4–3.5](https://www.qsl.net/kb9mwr/projects/dv/nxdn/NXDN-TS-1-A_v0103.pdf#page=27).

The generic headline keeps its plain α 0.2 RRC for comparison with stored measurements and
plain transmitters. On a standard NXDN48 call this gave 902.5 / 297.0, opening .390, for
1050 / 350. Use the **NXDN48/dPMR corrected view** for the stepped pulse. It uses the NXDN
receive taps. On random 2400 Bd symbols at the same levels it read 1044.4 / 348.8, opening
.963. On plain RRC symbols the plain view read 1050.8 / 350.9, opening .971. This checks
the physical pulse only. The generic analyser does not decode dPMR signalling.

## P25 Phase 1 C4FM

[TIA-102.BAAA-A §§9.2–9.4](https://www.qsl.net/kb9mwr/projects/dv/apco25/TIA-102-BAAA-A-Project_25-FDMA-Common_Air_Interface.pdf#page=53)
uses a full raised cosine, α 0.2, divided by sinc on transmit. The one-symbol receive
integrator supplies the complementary sinc. Workbench keeps that integration and limits
the discriminator to the 2880 Hz band edge to exclude out-of-band noise. On a clean
six-frame call it read 1802.1 / 601.6 for 1800 / 600, opening .923. A weak raw clock can
now reach the frame sync and BCH NID check. At 10 dB the same three seeded calls went
from 169, 146 and 163 wrong decisions to 5, 11 and 1 per 8136 bits with a lower detection
threshold. This small set does not establish a sensitivity limit.

The card compares the C4FM eye with plain α 0.2 RRC. A better plain eye warrants checking
the transmitter and channel. The level readings and decode stay on C4FM.

## Generic 4800 Bd

There is no single 4800 Bd pulse. The headline uses α 0.5 RRC to match the
[M17 physical layer](https://spec.m17project.org/files/M17_spec.pdf#page=14). A random
2400 / 800 signal read 2400.2 / 801.9, opening .983. The α 0.2 RRC view matches
[DMR §10.2.2](https://www.etsi.org/deliver/etsi_ts/102300_102399/10236101/02.07.01_60/ts_10236101v020701p.pdf#page=112).
The DMR analyser read 1945.4 / 649.4 for 1944 / 648, opening .961.
Use the dedicated P25 and NXDN96 cards for their different sinc corrections.

## Evidence and limits

Run `.venv/bin/pytest -q tests/test_receiver_controls.py tests/test_d890_round1.py`.
The reference modulator evaluates the transmit spectra independently of the receive taps.
The clean framed checks cover 80%, 100% and 130% level, with a 1% tolerance on each level.
DMR and P25 use SDK frame bits. The generic tests use unframed symbols. Real NXDN examples
include a standard-shaped D890 and a closer plain-RRC match on the DM-32UV. A larger eye
compares two hypotheses only. Neither a close result nor two poor eyes identify a pulse.
Real P25 and dPMR calibration remains unverified.
