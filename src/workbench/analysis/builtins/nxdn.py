"""Key-up-scope built-in: NXDN 4-level FSK, NXDN48 and NXDN96 (eye, levels, frames, call and voice frames). See
nxdn.md."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis import digital_options, framed_voice, pulse, voice_hook
from workbench.analysis.builtins.fsk4 import (
    MIN_LINE,
    NO_EYE,
    RATE_TOLERANCE_HZ,
    SYNC_VALUE,
    Skipped,
    _clean,
)
from workbench.analysis.declare import units, value
from workbench.analysis.framed_fsk import FramedFskAnalyser, FrameSync
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.dsp import fsk4 as dsp
from workbench.dsp import nxdn
from workbench.dsp.fm import clock_line

NAME = "nxdn"
VERSION = "2.1.1"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

RATES = (48, 96)
NO_CLOCK = "no 2400 or 4800 Bd symbol clock"
NO_SYNC = "no NXDN frame sync"
SUMMARY = (
    "Measures an NXDN key-up (NXDN48 or NXDN96) through the standard receive filter: eye and levels, RAN, frame "
    "counts, the call's unit and group IDs, cipher type, a BER estimate and AMBE+2 voice frames from NXDN48 and "
    "half-rate NXDN96, decoded when you set your own decoder. Plain RRC is read beside it as a comparison only."
)
OPTIONS = digital_options.OPTIONS
_TRUSTED = "the eye is open enough to trust the decisions"
_CALL = "a call message (VCALL or TX_REL) was read"
_VOICED = "an NXDN48 or half-rate NXDN96 key-up has voice frames"
_PLAIN = "the plain RRC comparison found NXDN frames"
VALUES = {
    "sync": SYNC_VALUE,
    "nxdn_rate": value(None, "48 (2400 symbols/s, 6.25 kHz channel) or 96 (4800 symbols/s, 12.5 kHz channel)."),
    "symbol_rate_hz": value("Hz", "Measured symbol clock: the strongest line near 2400 or 4800."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the eye was fitted on."),
    "analysed_s": digital_options.ANALYSED_S,
    "outer_hz": value("Hz", "Outer symbol deviation through the standard NXDN receive filter (1050 or 2400 nominal)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the standard NXDN receive filter (350 or 800 nominal)."),
    "ratio": value("ratio", "Inner over outer deviation (0.333 nominal)."),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the standard NXDN eye."),
    "eye_open": value("fraction", "Standard NXDN eye opening: 1 is fully open, 0 or below is closed."),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view."),
    "nxdn_shaping": value(None, "Better-supported pulse hypothesis (spec or plain_rrc), absent on weak or tied eyes."),
    "nxdn_eye_margin": value("fraction", "Absolute difference between the standard and plain RRC eye openings."),
    "nxdn_standard_read": value(
        None,
        "True when the frames were read through the standard receive filter, as every figure here is. False when "
        "only the plain RRC comparison found frames: the key-up is NXDN but the standard filter could not read it.",
    ),
    "nxdn_zero_sacch": value("blocks", "SACCH blocks with all 60 bits zero after descrambling."),
    "ber_errors": value("bits", "Total signalling disagreements counted, through the standard receive filter."),
    **{
        f"nxdn_{part}_{field}": value(unit, f"{part.replace('_', ' ')} {meaning}")
        for part in ("sync", "lich_filler", "sacch", "facch1_first", "facch1_second")
        for field, unit, meaning in (
            ("errors", "bits", "disagreements counted."),
            ("bits", "bits", "bits checked."),
            ("excluded", "blocks", "blocks excluded after a failed CRC."),
        )
        if field != "excluded" or part not in ("sync", "lich_filler")
    },
    "plain_rrc_outer_hz": value("Hz", "Outer deviation through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_inner_hz": value("Hz", "Inner deviation through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_eye_snr_db": value("dB", "Eye SNR through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_eye_open": value("fraction", "Eye opening through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_frames": value("frames", "Comparison only: frames found through the plain RRC filter."),
    "plain_rrc_frames_expected": value(
        "frames", "Comparison only: complete frame slots supported by this view.", _PLAIN
    ),
    "plain_rrc_sacch_ok": value("blocks", "Comparison only: SACCH blocks whose CRC passed.", _PLAIN),
    "plain_rrc_facch1_ok": value("blocks", "Comparison only: FACCH1 blocks whose CRC passed.", _PLAIN),
    "plain_rrc_ber_est": value(
        "fraction", "Comparison only: the signalling disagreement rate through plain RRC.", _PLAIN
    ),
    "plain_rrc_ber_errors": value("bits", "Comparison only: signalling disagreements through plain RRC.", _PLAIN),
    "plain_rrc_ber_bits": value("bits", "Comparison only: coded bits that count covers.", _PLAIN),
    "plain_rrc_ran": value(None, "Comparison only: the RAN read through plain RRC, or null.", _PLAIN),
    "plain_rrc_src": value(None, "Comparison only: the source unit ID read through plain RRC, or null.", _PLAIN),
    "plain_rrc_dst": value(None, "Comparison only: the destination ID read through plain RRC, or null.", _PLAIN),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null."),
    "nominal_outer_hz": value("Hz", "The rate's nominal outer deviation: 1050 (NXDN48) or 2400 (NXDN96)."),
    "nominal_inner_hz": value("Hz", "The rate's nominal inner deviation: 350 or 800."),
    "outer_vs_nominal_pct": value("%", "Outer deviation against the nominal, in percent.", _TRUSTED),
    "inner_vs_nominal_pct": value("%", "Inner deviation against the nominal, in percent.", _TRUSTED),
    "nxdn_frames": value("frames", "Frames found: a frame sync word on the frame grid with a LICH that passes."),
    "nxdn_frames_expected": value("frames", "Complete frame slots supported by the signal."),
    "nxdn_start_known": value(None, "A header follows a complete slot of preamble or padding."),
    "nxdn_end_known": value(None, "A TX_REL confirms the end of the frame span."),
    "nxdn_frame_share": value("fraction", "Frames found over frames expected."),
    "nxdn_ran": value(None, "The radio access number (0-63) most SACCHs carry, or null when none passed its CRC."),
    "nxdn_rans_seen": value(None, "How many different RANs were read: 1 on a healthy over."),
    "nxdn_rf_channel": value(None, "The LICH's RF channel type: RCCH, RTCH, RDCH (conventional) or RTCH-C."),
    "nxdn_direction": value(None, "inbound (from a mobile) or outbound, from the LICH."),
    "nxdn_sacch_ok": value("blocks", "SACCH blocks whose CRC passed."),
    "nxdn_facch1_ok": value("blocks", "FACCH1 blocks whose CRC passed."),
    "nxdn_messages": value(None, "FACCH1 messages read, by name: VCALL, TX_REL and so on."),
    "nxdn_call": value(None, "group, individual, broadcast or another call type.", _CALL),
    "nxdn_src": value(None, "The source unit ID (16 bits).", _CALL),
    "nxdn_dst": value(None, "The destination: a group ID or a unit ID (16 bits).", _CALL),
    "nxdn_call_from": value(None, "Where the call was read: facch1, or sacch (four SACCHs of a superframe).", _CALL),
    "nxdn_cipher": value(None, "none, scramble, des or aes, from the VCALL; null when only a TX_REL was read.", _CALL),
    "nxdn_key_id": value(None, "The cipher key ID from the VCALL, or null.", _CALL),
    "nxdn_voice_frames": value(
        "frames",
        "72-bit AMBE+2 frames in the key-up's frames file (four per voice frame), erasures included. The workbench "
        "does not decode them itself: with an NXDN voice decoder set in the config it hands the file to it (voice_*).",
        _VOICED,
    ),
    "ber_est": value(
        "fraction",
        "Signalling disagreement rate through the standard receive filter, over the frame sync word, LICH filler "
        "and the SACCH and FACCH1 blocks whose CRC passed. Never the voice bits.",
    ),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers."),
    **voice_hook.values_declared("nxdn"),
}
UNITS = units(VALUES)
FRAMES_LAYOUT = (
    "10-byte records, one per 20 ms AMBE+2 frame: a status byte (0 received, 1 erasure: the frame was not found or "
    "that half of it carried signalling, and the payload is zero) then the frame's 72 bits, MSB first, as they are "
    "on air with NXDN's scrambling removed; no vocoder FEC or de-interleave is applied."
)
ERASURE = b"\x01" + bytes(9)
NXDN96_LAYOUT = (
    "10-byte records, one per 20 ms AMBE+2 frame: a status byte (0 received, 1 erasure: a voice frame was lost, "
    "and the payload is zero) then 72 bits, MSB first, as they are on air with NXDN's scrambling removed. "
    "Signalling frames take no audio time."
)
# What the frame search hands on when only the plain RRC comparison found NXDN: the key-up is identified, with no
# frame, ID or error figure, since none was read through the standard filter.
UNREAD: dict = {"frames": [], "unread": True}
VIEW_NOTE = (
    "The headline view is the standard NXDN receive filter (root-raised cosine alpha 0.2 times x/sin(x)): "
    "a transmitter that follows the standard reads +-{outer:.0f} Hz outer and +-{inner:.0f} Hz inner there."
)
PLAIN_NOTE = (
    "Plain RRC gives the more open eye: this transmitter looks off standard. The standard view can overstate "
    "deviation for that pulse. Two receive filters cannot identify the transmitter shape conclusively."
)
DECODE_NOTE = (
    "Every frame count, check, ID, error figure and the voice come from the standard receive filter. The plain RRC "
    "figures are a comparison only."
)
COMPARE_NOTE = (
    "Signalling errors: {std} through the standard filter ({std_errors} of {std_bits} bits), {plain} through plain "
    "RRC ({plain_errors} of {plain_bits} bits)."
)
PLAIN_FRAMES_NOTE = "Frames found: {std} through the standard filter, {plain} through plain RRC."
UNREAD_NOTE = (
    "This is NXDN, but it could not be read through the standard receive filter: no frame passed its checks there. "
    "The plain RRC comparison found {frames} frames. The standard counts are zero, there is no error estimate and "
    "no voice was taken."
)
UNREAD_OFF_STANDARD = " This transmitter looks off standard."
UNREAD_REASON = "The standard receive filter read no NXDN frames, so no voice was taken."
VIEWS = ("spec", "plain_rrc")
ENCRYPTED_REASON = "The call is encrypted: its voice is not handed to the decoder."
ENCRYPTED_NOTE = (
    "The call is encrypted ({cipher}): the frames file holds cipher text and was not handed to the decoder."
)
NXDN96_NOTE = "Voice not handled: NXDN96 full-rate voice is unsupported."
NXDN96_UNKNOWN_NOTE = "Voice not extracted: the NXDN96 voice option could not be read."
HALF_RATE_VOICE = 2
VOICE_PAYLOAD_OFFSET_S = {48: 0.02, 96: 0.01}  # 48 symbols from RF frame sync to the voice payload


def _percent(errors: int, bits: int) -> str:
    return f"{100 * errors / bits:.2f} %" if bits else "no estimate"


def _evidence(over) -> dict | None:
    """What says the key-up is NXDN: the standard filter's frames, or the plain RRC comparison's when the standard
    filter read none. For detection only: nothing reported is taken from the comparison."""
    if over.found is UNREAD:
        return over.sync.shaping["compared"]
    return over.found


def voice_frames(found: dict, instants: np.ndarray, rate: int) -> dict | None:
    """Collect AMBE+2 records between the first and last voiced RF frames, filling lost voice with erasures."""
    carries_voice = all if rate == 96 else any
    voiced = [f for f in found["frames"] if carries_voice(v is not None for v in f["voice"])]
    if not voiced:
        return None
    by_index = {f["index"]: f for f in found["frames"]}
    out = bytearray()
    records = []
    last_voice = voiced[0]["index"]
    for index in range(voiced[0]["index"], voiced[-1]["index"] + 1):
        frame = by_index.get(index)
        if rate == 96:
            if frame is not None:
                if not all(v is not None for v in frame["voice"]):
                    continue
                last_voice = index
            elif (index - last_voice) % 2:
                continue  # voice alternates with signalling, which takes no audio time
        for slot, packed in enumerate(frame["voice"] if frame else [None] * 4):
            out += ERASURE if packed is None else b"\x00" + packed
            offset = (index - voiced[0]["index"]) * nxdn.FRAME_DIBITS / nxdn.SYMBOL_RATE[rate]
            kind = "received" if packed is not None else ("lost" if frame is None else "non_voice")
            records.append((offset + slot * framed_voice.FRAME_S, kind))
    return {
        "data": bytes(out),
        "frames": len(out) // 10,
        "erasures": sum(1 for i in range(0, len(out), 10) if out[i] == 1),
        "t0": float(instants[voiced[0]["start"]]) / dsp.F4,
        "records": records,
    }


def write_frames(voice: dict, n: int, folder: Path, rate: int) -> None:
    """Write `{n}.frames` and `{n}.json` (format `nxdn-ambe72-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "nxdn-ambe72-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "rate": rate,
        "layout": NXDN96_LAYOUT if rate == 96 else FRAMES_LAYOUT,
        "record_t0_s": [
            round(voice["t0"] + VOICE_PAYLOAD_OFFSET_S[rate] + offset, 7) for offset, _ in voice["records"]
        ],
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


class NxdnAnalyser(FramedFskAnalyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS
    voice_count_key = "nxdn_voice_frames"

    def clock_candidates(self, x: np.ndarray, sample_rate: int, *, expect: bool = False):
        lines = sorted(
            ((rate, clock_line(x, sample_rate, nxdn.SYMBOL_RATE[rate], RATE_TOLERANCE_HZ)) for rate in RATES),
            key=lambda item: -item[1],
        )
        found = [item for item in lines if item[1] >= MIN_LINE]
        if not found and not expect:
            # A spec-shaped pulse can bury the clock on the raw discriminator. Look again through each
            # receive filter. Use a local median since most of the usual band is now in the stopband.
            # Keep the raw line for reporting and still require the usual frame grid and valid LICH.
            for rate, line in lines:
                baud = nxdn.SYMBOL_RATE[rate]
                filtered = signal.fftconvolve(x, nxdn.rx_taps(sample_rate // baud), mode="same")
                if (
                    clock_line(filtered, sample_rate, baud, RATE_TOLERANCE_HZ, band=(0.9 * baud, 1.1 * baud))
                    >= MIN_LINE
                ):
                    found.append((rate, line))
        return (None if found else Skipped(NO_CLOCK)), (lines if expect else found)

    @staticmethod
    def frame_counts(found, values):
        frames = found["frames"]
        lich = Counter((f["lich"]["rf"], f["lich"]["outbound"]) for f in frames).most_common(1)[0][0]
        values.update(
            nxdn_frames=len(frames),
            nxdn_frames_expected=found["slots"],
            nxdn_start_known=found["start_known"],
            nxdn_end_known=found["end_known"],
            nxdn_frame_share=_clean(len(frames) / found["slots"], 3),
            nxdn_ran=found["ran"],
            nxdn_rans_seen=found["rans_seen"],
            nxdn_rf_channel=lich[0],
            nxdn_direction="outbound" if lich[1] else "inbound",
            nxdn_sacch_ok=sum(1 for f in frames if f["sacch"] and f["sacch"]["ok"]),
            nxdn_facch1_ok=sum(1 for f in frames for m in f["facch1"] if m["ok"]),
            nxdn_messages=dict(sorted(found["messages"].items())),
        )

    @staticmethod
    def clock_reading(clock, sample_rate, reading):
        rate, line = reading
        baud = nxdn.SYMBOL_RATE[rate]
        measured = dsp.sym_rate(clock, sample_rate)[0]
        if abs(measured - baud) > RATE_TOLERANCE_HZ:
            measured = float(baud) if line >= MIN_LINE else None
        return measured, line

    @staticmethod
    def has_voice(over):
        """Detection only: whether the key-up carries voice frames, through either filter (see `_evidence`)."""
        return any(v is not None for frame in _evidence(over)["frames"] for v in frame["voice"])

    def primary(self, acquired):
        """The over the card describes: one the standard filter read, when there is one."""
        read = [over for over in acquired if over.found and over.found is not UNREAD]
        return super().primary(read or acquired)

    def sync_eye(self, full, core, candidates, *, fit):
        """Read the key-up through both receive views at each candidate rate. Everything reported is read through
        the standard filter. The plain RRC reading is kept beside it as a comparison, and only decides one thing:
        whether a key-up the standard filter cannot read is NXDN at all."""
        fallback = unread = None
        for rate, _ in candidates:
            sps = dsp.F4 // nxdn.SYMBOL_RATE[rate]
            tried = {}
            for name in VIEWS:
                rx = nxdn.rx_taps(sps, plain=name == "plain_rrc")
                view = self.fit_matched_eye(core, rx, sps=sps)
                if view is not None:
                    levels, instants = dsp.slice_symbols(full, rx, view[0]["slope"], sps, fit=fit)
                    found = nxdn.inspect(nxdn.to_dibits(levels))
                    if found and not (found["start_known"] and found["end_known"]):
                        lo, hi = np.searchsorted(instants, [fit.start, fit.stop]) if fit else (0, len(instants))
                        samples = signal.fftconvolve(full, rx, "same")[instants]
                        nxdn.extend_span(found, samples, view[0]["levels_hz"], lo, hi)
                    tried[name] = {"view": view, "instants": instants, "levels": levels, "found": found}
            if "spec" not in tried:
                continue
            spec, plain = tried["spec"], tried.get("plain_rrc")
            shape = None
            if plain is not None:
                closer = pulse.fit(spec["view"][0], plain["view"][0])
                shape = "spec" if closer == pulse.STANDARD else closer
            found, compared = spec["found"], plain["found"] if plain is not None else None
            only_plain = found is None and compared is not None
            shaping = {"shape": shape, "compared": compared, **{name: tried[name]["view"][0] for name in tried}}
            setup = FrameSync(
                spec["view"], spec["instants"], UNREAD if only_plain else found, len(spec["levels"]), sps, rate, shaping
            )
            if found is not None:
                return setup
            if only_plain:
                unread = unread or setup
            elif fallback is None:
                fallback = setup
        return unread or fallback

    @staticmethod
    def verified_sync(over):
        """Detection only: a SACCH passed its CRC, through either filter (see `_evidence`)."""
        return any(f["sacch"] and f["sacch"]["ok"] for f in _evidence(over)["frames"])

    @staticmethod
    def write_over_frames(voice, n, folder, acquisition):
        write_frames(voice, n, folder, acquisition.sync.protocol_rate)

    def describe_voice(self, over):
        if over.found is None:
            return framed_voice.VoiceOver(over, reason="No NXDN frame sync was found.")
        if over.found is UNREAD:
            return framed_voice.VoiceOver(over, reason=UNREAD_REASON)
        rate = over.sync.protocol_rate
        found = over.found
        instants = over.keyup_instants()
        duration = nxdn.FRAME_DIBITS / nxdn.SYMBOL_RATE[rate]
        times = [float(instants[frame["start"]]) / dsp.F4 for frame in found["frames"]]
        signals = [
            (at, at + duration)
            for at, frame in zip(times, found["frames"], strict=True)
            if all(v is None for v in frame["voice"])
        ]
        output = framed_voice.VoiceOver(
            over,
            payload_offset_s=VOICE_PAYLOAD_OFFSET_S[rate],
            signalling=signals,
            rf_bounds=(times[0], times[-1] + duration),
        )
        call = found["call"] or {}
        if not self.has_voice(over):
            output.reason = "No NXDN voice frames were found."
        elif rate == 96 and call.get("mode") != HALF_RATE_VOICE:
            output.reason = output.note = NXDN96_NOTE if call else NXDN96_UNKNOWN_NOTE
        else:
            output.voice = voice_frames(found, instants, rate)
            cipher = call.get("cipher")
            if output.voice is None:
                output.reason = "No complete NXDN voice frames were found."
            elif cipher not in (None, "none"):
                output.reason = ENCRYPTED_REASON
                output.note = ENCRYPTED_NOTE.format(cipher=cipher)
        return output

    @staticmethod
    def add_shaping(values, notes, shaping, found) -> None:
        """Which transmit shape the eye matches, and the plain RRC comparison beside the standard reading."""
        if shaping is None:
            return
        if shaping["shape"] is not None:
            values["nxdn_shaping"] = shaping["shape"]
        plain = shaping.get("plain_rrc")
        if plain is not None:
            values.update(
                nxdn_eye_margin=_clean(abs(plain["eye_open"] - shaping["spec"]["eye_open"]), 3),
                plain_rrc_outer_hz=_clean(plain["outer_hz"], 1),
                plain_rrc_inner_hz=_clean(plain["inner_hz"], 1),
                plain_rrc_eye_snr_db=_clean(plain["eye_snr_db"], 1),
                plain_rrc_eye_open=_clean(plain["eye_open"], 3),
            )
        compared = shaping["compared"]
        values["plain_rrc_frames"] = len(compared["frames"]) if compared else 0
        if compared:
            frames = compared["frames"]
            errors, bits, _ = compared["ber"]
            call = compared["call"] or {}
            values.update(
                plain_rrc_frames_expected=compared["slots"],
                plain_rrc_sacch_ok=sum(1 for f in frames if f["sacch"] and f["sacch"]["ok"]),
                plain_rrc_facch1_ok=sum(1 for f in frames for m in f["facch1"] if m["ok"]),
                plain_rrc_ber_est=_clean(errors / bits, 5) if bits else None,
                plain_rrc_ber_errors=errors,
                plain_rrc_ber_bits=bits,
                plain_rrc_ran=compared["ran"],
                plain_rrc_src=call.get("src"),
                plain_rrc_dst=call.get("dst"),
            )
        if found is UNREAD:
            off = UNREAD_OFF_STANDARD if values.get("nxdn_shaping") == "plain_rrc" else ""
            notes.append(UNREAD_NOTE.format(frames=len(compared["frames"])) + off)
            return
        if found is not None:
            notes.append(DECODE_NOTE)
            if compared:
                errors, bits, _ = found["ber"]
                other, other_bits, _ = compared["ber"]
                notes.append(
                    COMPARE_NOTE.format(
                        std=_percent(errors, bits),
                        std_errors=errors,
                        std_bits=bits,
                        plain=_percent(other, other_bits),
                        plain_errors=other,
                        plain_bits=other_bits,
                    )
                )
                if len(compared["frames"]) != len(found["frames"]):
                    notes.append(PLAIN_FRAMES_NOTE.format(std=len(found["frames"]), plain=len(compared["frames"])))
        if shaping["shape"] is None:
            notes.append("The two eye measurements give too little evidence to identify the pulse shape.")
        if shaping["shape"] == "plain_rrc":
            notes.append(PLAIN_NOTE)

    def protocol_results(self, found, values, notes, say):
        if found["rans_seen"] > 1:
            notes.append(f"{found['rans_seen']} different RANs were read in this key-up.")
        call = found["call"]
        if call:
            values.update(
                nxdn_call=call["call"],
                nxdn_src=call["src"],
                nxdn_dst=call["dst"],
                nxdn_call_from=call["from"],
                nxdn_cipher=call.get("cipher"),
                nxdn_key_id=call.get("key"),
            )
        errors, bits, counted = found["ber"]
        values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
        values.update(ber_errors=errors, nxdn_zero_sacch=found["zero_sacch"])
        for name, (wrong, total, excluded) in found["ber_parts"].items():
            values[f"nxdn_{name}_errors"] = wrong
            values[f"nxdn_{name}_bits"] = total
            if name not in ("sync", "lich_filler"):
                values[f"nxdn_{name}_excluded"] = excluded
        if errors or any(part[2] for part in found["ber_parts"].values()):
            notes.append("BER measures signalling code disagreements. The transmitted bits alone can cause them.")
        if values["nxdn_frame_share"] < 0.8:
            notes.append(f"BER covers {counted} of {found['slots']} frames. Missing frames are outside the estimate.")
        elif bits < 2000:
            notes.append(f"BER covers only {bits} bits, so the rate is coarse.")
        say(0.7)

    def project(self, over, audio, analysed_s, capped, near_gap, expect, say):
        skipped, measured, line, offset, core = over.clock_skip, over.rate, over.line, over.offset, over.core
        if core is None:
            if not expect:
                return skipped
            return self.short_diagnostic(skipped, round(analysed_s * audio.rate), audio, near_gap, say)
        if over.sync is None:
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(None, line, offset, analysed_s)
            notes = self.diagnostic_notes(skipped, "An eye fit is needed to search for NXDN frame sync.")
            notes.extend([NO_EYE, *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say)
        rate, sps, matched_view, found = over.sync.protocol_rate, over.sync.sps, over.sync.matched_view, over.found
        if found is None and not expect:
            return Skipped(NO_SYNC)
        say(0.5)
        matched, _, symbols = matched_view
        nominal_outer, nominal_inner = nxdn.NOMINAL_HZ[rate]
        try:
            views = self.fit_synced_views(core, matched_view, "nxdn", sps=sps)
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(measured, line, offset, analysed_s)
            values.update(
                nxdn_rate=rate,
                nxdn_frames=len(found["frames"]) if found else 0,
                eye_snr_db=_clean(matched["eye_snr_db"], 1),
            )
            sync_note = "NXDN frame sync was found." if found else "No NXDN frame sync was found."
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend(["The raw eye could not be fitted.", *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say, sync=found is not None)
        values = {"nxdn_rate": rate, **self.clock_values(measured, line, offset, matched, analysed_s)}
        values.update(self.eye_values(matched, views["raw"][0]))
        notes = [VIEW_NOTE.format(outer=nominal_outer, inner=nominal_inner), *self.capture_notes(capped, near_gap)]
        self.add_shaping(values, notes, over.sync.shaping, found)
        self.add_reliability(values, notes, matched)
        self.add_nominal(values, (nominal_outer, nominal_inner))
        if found is UNREAD:
            # NXDN by the plain RRC comparison alone: identified, with nothing read through the standard filter.
            values.update(
                sync=True,
                nxdn_standard_read=False,
                nxdn_frames=0,
                nxdn_frames_expected=0,
                nxdn_frame_share=None,
                nxdn_sacch_ok=0,
                nxdn_facch1_ok=0,
            )
        elif found is not None:
            values["nxdn_standard_read"] = True
            self.frame_counts(found, values)
        self.compare_nominal(values, matched)
        if found is UNREAD:
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "NXDN frame sync was found through plain RRC only."))
        elif found is not None:
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "NXDN frame sync was found."))
            self.protocol_results(found, values, notes, say)
        else:
            values.update(sync=False, nxdn_frames=0)
            notes.extend(self.diagnostic_notes(skipped, "No NXDN frame sync was found."))
        return self.finish_synced(views, symbols, values, notes, say, sps=sps)


def gate(audio: KeyAudio) -> tuple[Skipped | None, list[tuple[int, float]], int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, the candidate rates
    as `(rate, raw line)`, strongest raw line first, the samples inside the cap)."""
    return NxdnAnalyser(digital_options.DEFAULT_MAX_ANALYSED_S).select_clocks(audio)


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    progress=None,
    expect: bool = False,
    n: int | None = None,
    voice_dir: Path | None = None,
    frames_dir: Path | None = None,
    decoder: dict | None = None,
) -> dict | Skipped:
    """Gate the key-up (a 2400 or 4800 Bd clock, then NXDN frame sync words on a frame grid), then measure it.
    Returns `Skipped` or the result. With `expect`, a valid clock can produce an eye without frame sync.

    `frames_dir` is where the AMBE+2 frames file goes (`{n}.frames` and `{n}.json`); None writes nothing. `decoder` is
    the config's `decoders.nxdn`: when it is set and a frames file was written, the owner's program decodes the voice
    from it into `voice_dir` (`k{n:02d}-voice.wav`)."""
    return NxdnAnalyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        progress=progress,
        expect=expect,
        n=n,
        voice_dir=voice_dir,
        frames_dir=frames_dir,
        decoder=decoder,
    )
