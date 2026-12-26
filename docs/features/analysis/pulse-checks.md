# Which four-level deviation to use

The transmitter and receive filter together set the deviation at each decision instant. Here
sinc means sin(πfT)/(πfT), T is one symbol period and RRC means root-raised cosine.
Readings below are magnitudes in Hz, outer then inner. Opening is a fraction.

## dPMR and generic 2400 Bd

[ETSI TS 102 490 V1.9.1 §12.2.2.2, figure 12b](https://www.etsi.org/deliver/etsi_ts/102400_102499/102490/01.09.01_60/ts_102490v010901p.pdf#page=55)
starts with a stepped NRZ waveform. Holding the level for T supplies a sinc factor before the
α 0.2 RRC. The complementary receiver applies RRC divided by sinc. This is also the pair in
[NXDN TS 1-A §§3.4–3.5](https://www.qsl.net/kb9mwr/projects/dv/nxdn/NXDN-TS-1-A_v0103.pdf#page=27).

The generic 2400 Bd card reads the key-up through both receive filters and takes its headline
from the **standard view**, which uses the NXDN receive taps. The **plain RRC view** (α 0.2,
no sinc) stays beside it, and the stored `outer_hz` values are still the plain reading. On a
standard NXDN48 call the plain view gave 902.5 / 297.0, opening .390, for 1050 / 350. On
random 2400 Bd symbols sent with the standard pulse at those levels the standard view read
1044.4 / 348.8, opening .927 at 30 dB. On plain RRC symbols the plain view read
1050.8 / 350.9, opening .972, and the standard view 1221 / 407, opening .28: a plain
transmitter reads about 17 % high through the standard filter.

The card says which view opens the eye wider (`pulse_fit`), by the rule the NXDN card uses:
a gap of .03 or less, a better eye under 6 dB or one under .2 open is "can't tell". See
[the 2400 Bd standard view](fsk4.md#the-2400-bd-standard-view).

Two real dPMR radios, run `20261225-230547-free` (nine key-ups) and `20261225-224007-free`
(ten), nominal 1050 / 350:

| Radio | Key-ups | Standard view: outer, opening, eye SNR | Plain RRC view: outer, opening, eye SNR | Fits |
| --- | --- | --- | --- | --- |
| DM-32 | 12 | 1051 to 1056, .36 to .44, 12.4 to 13.1 dB | 920 to 931, .16 to .20, 8.4 to 8.6 dB | standard |
| DM-1701 | 7 | 1158 to 1180, .16 to .19, 8.2 to 8.9 dB | 991 to 995, .65 to .68, 16.5 to 17.0 dB | plain RRC |

The DM-32 follows the standard pulse at the nominal deviation, with an eye well short of the
synthetic one. The DM-1701 fits plain RRC and reads about 6 % under nominal through it.
This checks the physical pulse only. The generic analyser does not decode dPMR signalling: the [dpmr](dpmr.md)
analyser does, through the same standard receive filter.

## P25 Phase 1 C4FM

[TIA-102.BAAA-A §§9.2–9.4](https://www.qsl.net/kb9mwr/projects/dv/apco25/TIA-102-BAAA-A-Project_25-FDMA-Common_Air_Interface.pdf#page=53)
uses a full raised cosine, α 0.2, divided by sinc on transmit. The one-symbol receive
integrator supplies the complementary sinc. Workbench keeps that integration and limits
the discriminator to the 2880 Hz band edge to exclude out-of-band noise. On a clean
six-frame call it read 1802.1 / 601.6 for 1800 / 600, opening .923. A weak raw clock can
now reach the frame sync and BCH NID check. At 10 dB the same three seeded calls went
from 169, 146 and 163 wrong decisions to 5, 11 and 1 per 8136 bits with a lower detection
threshold. This small set does not establish a sensitivity limit.

Three real radios were measured on 17 December 2026 (runs `default/20261217-140450-free` and
`default/20261217-141910-free`, nominal 1800 / 600): a DM-32UV read
1759 / 593 (2 % low), an older DM-1701 2242 / 755 (25 % high) and a newer DM-1701
1614 / 544 (10 % low). Every key-up had BER 0 and each radio held within 0.3 %, with and
without an attenuator. The radios disagree with each other, so this shows the analyser
reads real C4FM consistently. It is not a calibration against a reference source.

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
The dPMR readings above come from two radios on the owner's bench, with no reference
transmitter or deviation meter beside them, and the same holds for the P25 radios: these
are real readings, not calibrations.
Run `.venv/bin/pytest -q tests/test_fsk4_standard.py` for the 2400 Bd rule.
