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

The first over with voice supplies the card, summary and export values. Without voice, they describe the first confirmed over. `ysf_frames_expected` counts 100 ms slots
spanned by the first and last checked FICH. It cannot reveal losses at either edge. A checked FICH counts even
when the payload is cut short. `ber_est` compares the received sync and coded FICH with their expected bits,
240 bits per accepted frame. Read this estimate alongside `ysf_frame_share`. Neither missing frames nor
payload bits contribute to it.

The light result in `ysf.json` points to `ysf/kNN.json`. Its `ysf_overs` array contains a list of checked frames
for each confirmed RF candidate, in time order. Each frame includes its capture time `t0_s`, local dibit index
`start`, four FICH information bytes as hex, FI, CM, FN, FT, DT, width, DG-ID, sync and FICH error counts,
callsign checks and any addresses read. A complete frame includes `air_hex`, the 120 received bytes in on-air
order, MSB first, before correction. The Inspector shows them under **YSF frame log**.

## Voice

The analyser keeps voice from complete communication frames with a checked FICH. The owner's existing
[voice decoder settings](../../guide/voice-decoder.md) provide speech. No extra decoder setting is needed.

| YSF mode | Setting | What goes to the decoder |
| --- | --- | --- |
| V/D 1 | `decoders.dmr` | Five 72-bit AMBE+2 blocks in [DMR order](../../reference/dmr-frames.md) |
| V/D 2 | `decoders.dmr` | Five 104-bit blocks. Undo the interleave and whitening, vote on 27 triplets, keep the 22 remaining speech bits and apply DMR channel coding to the resulting 49 bits |
| Voice FR | `decoders.p25` | Five 144-bit blocks in [P25 order](../../reference/p25-frames.md). The subheader (FN 0, FT 1) has speech in the final two slots only |
| Data FR | None | No speech |

Each revision stores `ysf/{n}.frames` and `ysf/{n}.json` for the primary voice segment, and a pair per segment
under `ysf/transmissions/kNN/over-NN/`. The sidecar identifies the decoder format and gives key-up-relative
playback times in `record_t0_s`. Each 100 ms frame starts its five nominal 20 ms audio slots at frame sync.
These times describe speech playback. The RF payload occupies only the final 75 ms of the frame.
Missing slots between received blocks become erasures. Signalling and lost slots remain distinct in the voice map.

The card plays the primary segment and offers a WAV and, when available, MP3. Use the Inspector timeline
to hear all decoded segments at their capture times. A change between V/D and Voice FR starts a fresh
decoder even if the carrier stays up. Missing decoders and decoder failures leave the signalling results intact.

## References

- [Yaesu Amateur Radio Digital Standards v1.02](https://yaesu.com/Files/4CB893D7-1018-01AF-FA97E9E9AD48B50C/Yaesu_Amateur%20Radio%20Digital%20Specs_1V02_EN-GB.pdf), sections 3 and 4
- [MMDVM-Host FICH fields](https://github.com/g4klx/MMDVM-Host/blob/master/YSFFICH.cpp) and [payload layout](https://github.com/g4klx/MMDVM-Host/blob/master/YSFPayload.cpp)

- [YSF interoperability notes and V/D 2 silence vector](https://github.com/va3bpf/OpenDMR/blob/develop/ysf/facts.md)

## Known gaps

- Tested with an independent synthetic encoder and IQ modulator. No off-air YSF recording has been verified.
- No WIRES-X application data or position decoding. A raw FM clip can still be inspected.
- Detect skips very short bursts and weak clocks. Try **Analyse as → ysf** for these.
- Contiguous calls with no RF break can share an over. Check the frame log for changes in sender or mode.
