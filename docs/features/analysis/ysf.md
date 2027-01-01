# Yaesu System Fusion

The `ysf` analyser measures a 4800 Bd C4FM signal and reads its frame information channel (FICH) and callsign data.
It distinguishes V/D 1, V/D 2, Voice FR and Data FR. A recording can start during an over. A checked communication
frame is enough to identify the mode, even without the header or a callsign.

## Detection and measurements

Detect applies the shared 4800 Bd clock check to each RF candidate in the first 10 s of a key-up by default.
If the raw clock is weak, it tests again through the matched filter, using the median from 4320 to 5280 Hz.
The reported clock rate and prominence come from the check that passed.
Set `analysers.ysf.options.max_analysed_s` to change the cap. Expect attempts a fit even after a rejected clock and
can return `sync: false` with a diagnostic. Off excludes the analyser. Confirmed YSF suppresses automatic FM.

The raw and matched eyes share a fitted clock. The matched filter is root-raised cosine with roll-off 0.2.
The FICH deviation flag selects the reference levels in Yaesu's Table 3-1. Wide is ±2700 / ±900 Hz and narrow
is ±1350 / ±450 Hz. The reported levels are measurements. A radio can transmit a different deviation from
the one it signals. An eye SNR below 6 dB suppresses comparisons against nominal.

The receiver searches for the 40-bit sync word `D471C9634D` with up to three bit differences. It deinterleaves
the next 100 dibits, decodes the terminated convolutional code, corrects up to three errors in each of four
extended Golay words and requires CRC-16 on the recovered information. A sync match alone cannot identify YSF.

The first communication frame supplies the mode, call type, DG-ID and deviation flag. If none was read, the first
checked FICH supplies them. The DG-ID uses the low seven bits of the last information byte, following current
Fusion practice. The original specification describes a squelch code there. Header and terminator payloads
and the appropriate communication slots can provide callsigns. Each block must pass its own CRC before
whitening is removed. Empty, non-printable or conflicting fields are omitted from the summary.

Call mode 1 has two interpretations. Yaesu v1.02 assigns two five-character radio IDs to the destination
field. Some repeaters use it for a second group mode. Ten asterisks are shown as a group destination.
For other values the receiver keeps all ten characters and labels the mode as ambiguous.

## Reading the results

The first confirmed over supplies the card, summary and export values. `ysf_frames_expected` counts 100 ms slots
spanned by the first and last checked FICH. It cannot reveal losses at either edge. A checked FICH counts even
when the payload is cut short. `ber_est` compares the received sync and coded FICH with their expected bits,
240 bits per accepted frame. Read this estimate alongside `ysf_frame_share`. Neither missing frames nor
payload bits contribute to it.

The light result in `ysf.json` points to `ysf/kNN.json`. Its `ysf_overs` array contains a list of checked frames
for each confirmed RF candidate, in time order. Each frame includes its capture time `t0_s`, local dibit index
`start`, four FICH information bytes as hex, FI, CM, FN, FT, DT, width, DG-ID, sync and FICH error counts,
callsign checks and any addresses read. A complete frame includes `air_hex`, the 120 received bytes in on-air
order, MSB first, before correction. The Inspector shows them under **YSF frame log**.

## References

- [Yaesu Amateur Radio Digital Standards v1.02](https://yaesu.com/Files/4CB893D7-1018-01AF-FA97E9E9AD48B50C/Yaesu_Amateur%20Radio%20Digital%20Specs_1V02_EN-GB.pdf), sections 3 and 4
- [MMDVM-Host FICH fields](https://github.com/g4klx/MMDVM-Host/blob/master/YSFFICH.cpp) and [payload layout](https://github.com/g4klx/MMDVM-Host/blob/master/YSFPayload.cpp)

## Known gaps

- Tested with an independent synthetic encoder and IQ modulator. No off-air YSF recording has been verified.
- No vocoder playback, WIRES-X application data or position decoding. A raw FM clip can still be inspected.
- Detect skips very short bursts and weak clocks. Try **Analyse as → ysf** for these.
- Contiguous calls with no RF break can share an over. Check the frame log for changes in sender or mode.
