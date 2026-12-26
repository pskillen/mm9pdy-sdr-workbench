"""Key-up-scope built-in: dPMR direct voice at 2400 symbols/s (eye, levels, frames, colour code, IDs and voice
frames). See dpmr.md."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis import digital_options, framed_voice, voice_hook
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
from workbench.dsp import dpmr
from workbench.dsp import fsk4 as dsp
from workbench.dsp.fm import clock_line
from workbench.dsp.nxdn import rx_taps, to_dibits  # TS 102 490 clause 12.2.2.2 is the filter pair NXDN uses

NAME = "dpmr"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

BAUD = dpmr.SYMBOL_RATE
SPS = dsp.F4 // BAUD
NO_CLOCK = "no 2400 Bd symbol clock"
NO_SYNC = "no dPMR frame sync"
SUMMARY = (
    "Measures a dPMR direct voice key-up (2400 symbols/s, 6.25 kHz channel): eye and levels, colour code, frame "
    "counts, the called and own IDs, call mode and format and a BER estimate over the signalling alone. It also "
    "writes the voice frames, decoded when you set your own decoder."
)
OPTIONS = digital_options.OPTIONS
_TRUSTED = "the eye is open enough to trust the decisions"
_CALLED = "a header or both control channel halves of the called ID passed their CRC"
_OWN = "a header or both control channel halves of the own ID passed their CRC"
_VOICED = "the call is a voice call and payload frames were found"
_PLAIN = "the plain RRC comparison found dPMR frames"
BER_PARTS = ("sync", "colour", "cch", "header", "end")
VALUES = {
    "sync": SYNC_VALUE,
    "symbol_rate_hz": value("Hz", "Measured symbol clock: the strongest line near 2400."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the eye was fitted on."),
    "analysed_s": digital_options.ANALYSED_S,
    "outer_hz": value("Hz", "Outer symbol deviation through the standard dPMR receive filter (1050 nominal)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the standard dPMR receive filter (350 nominal)."),
    "ratio": value("ratio", "Inner over outer deviation (0.333 nominal)."),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the standard dPMR eye."),
    "eye_open": value("fraction", "Standard dPMR eye opening: 1 is fully open, 0 or below is closed."),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view."),
    "dpmr_shaping": value(None, "Better-supported pulse hypothesis (spec or plain_rrc), absent on weak or tied eyes."),
    "dpmr_eye_margin": value("fraction", "Absolute difference between the standard and plain RRC eye openings."),
    "dpmr_standard_read": value(
        None,
        "True when the frames were read through the standard receive filter, as every figure here is. False when "
        "only the plain RRC comparison found frames: the key-up is dPMR but the standard filter could not read it.",
    ),
    "plain_rrc_outer_hz": value("Hz", "Outer deviation through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_inner_hz": value("Hz", "Inner deviation through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_eye_snr_db": value("dB", "Eye SNR through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_eye_open": value("fraction", "Eye opening through the plain root-raised cosine (alpha 0.2) view."),
    "plain_rrc_frames": value("frames", "Comparison only: payload frames found through the plain RRC filter."),
    "plain_rrc_frames_expected": value(
        "frames", "Comparison only: frame slots from its first frame to its last.", _PLAIN
    ),
    "plain_rrc_cch_ok": value("blocks", "Comparison only: control channel blocks whose CRC passed.", _PLAIN),
    "plain_rrc_cch_failed": value("blocks", "Comparison only: control channel blocks whose CRC failed.", _PLAIN),
    "plain_rrc_header_ok": value("blocks", "Comparison only: header blocks whose CRC passed.", _PLAIN),
    "plain_rrc_end_ok": value("blocks", "Comparison only: end frame blocks whose CRC passed.", _PLAIN),
    "plain_rrc_ber_est": value(
        "fraction", "Comparison only: the signalling disagreement rate through plain RRC.", _PLAIN
    ),
    "plain_rrc_ber_errors": value("bits", "Comparison only: signalling disagreements through plain RRC.", _PLAIN),
    "plain_rrc_ber_bits": value("bits", "Comparison only: coded bits that count covers.", _PLAIN),
    "plain_rrc_colour_code": value(None, "Comparison only: the colour code read through plain RRC, as hex.", _PLAIN),
    "plain_rrc_called_id": value(None, "Comparison only: the called ID read through plain RRC, as hex.", _PLAIN),
    "plain_rrc_own_id": value(None, "Comparison only: the own ID read through plain RRC, as hex.", _PLAIN),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null."),
    "nominal_outer_hz": value("Hz", "The nominal outer deviation: 1050."),
    "nominal_inner_hz": value("Hz", "The nominal inner deviation: 350."),
    "outer_vs_nominal_pct": value("%", "Outer deviation against the nominal, in percent.", _TRUSTED),
    "inner_vs_nominal_pct": value("%", "Inner deviation against the nominal, in percent.", _TRUSTED),
    "dpmr_frames": value(
        "frames", "Payload frames found: FS2 or the key-up's colour code on the 80 ms frame grid (four per superframe)."
    ),
    "dpmr_frames_expected": value(
        "frames",
        "Frame slots a payload frame was expected in: from the slot after the header, when it passed its CRC, to the "
        "slot before the end frame, when it was read. An edge that was not read is counted from the first or to the "
        "last frame found instead: see `dpmr_start_known` and `dpmr_end_known`.",
    ),
    "dpmr_frame_share": value(
        "fraction",
        "Frames found over frames expected. Frames lost before the first or after the last frame found are counted "
        "only when that edge is known.",
    ),
    "dpmr_start_known": value(None, "True when a header passed its CRC, so the first expected frame is known."),
    "dpmr_end_known": value(None, "True when the end frame was read, so the last expected frame is known."),
    "dpmr_colour_code": value(
        None, "The 24-bit channel (colour) code most frames carry, as six hex digits, or null when none was read."
    ),
    "dpmr_colour_number": value(None, "Its code number, 0 to 63 (TS 102 658 Table 6.1), or null."),
    "dpmr_colour_group": value(
        None, "TS 102 490's group for the code: A (initial services, ISF), B (configured services, CSF) or null."
    ),
    "dpmr_colour_codes_seen": value(None, "How many different colour codes were read: 1 on a healthy over."),
    "dpmr_header_ok": value("blocks", "Header information blocks (two are sent) whose CRC passed."),
    "dpmr_cch_ok": value("blocks", "Control channel blocks (one per frame) whose CRC passed."),
    "dpmr_cch_failed": value("blocks", "Control channel blocks of found frames whose CRC failed."),
    "dpmr_end_ok": value("blocks", "End frame blocks (two are sent) whose CRC passed."),
    "dpmr_called_id": value(None, "The called ID's 24 bits as sent, as hex.", _CALLED),
    "dpmr_called": value(
        None, "How the spec reads the called ID: a Common ID (ISF), seven dialled characters (CSF), or null.", _CALLED
    ),
    "dpmr_own_id": value(None, "The sending radio's own ID, 24 bits as sent, as hex.", _OWN),
    "dpmr_own": value(None, "How the spec reads the own ID, as dpmr_called.", _OWN),
    "dpmr_addressing": value(
        None, "isf (Common ID then 16 ones, on a Group A code), dialled (the B2 rule of Annex A) or unknown.", _CALLED
    ),
    "dpmr_ids_from": value(None, "Where the IDs were read: header, or cch (the control channel's 12-bit halves)."),
    "dpmr_mode": value(None, "The communication mode: voice, voice + slow data, a data type and so on."),
    "dpmr_format": value(None, "The communication format: peer-to-peer or all call."),
    "dpmr_version": value(None, "The version field: 0 is standard content; anything else is not."),
    "dpmr_emergency": value(None, "True when the emergency priority bit is set."),
    "dpmr_header_type": value(None, "The header's type: communication start on a voice call.", "a header was read"),
    "dpmr_voice_frames": value(
        "frames",
        "72-bit vocoder frames in the key-up's frames file (four per payload frame), erasures included. The workbench "
        "does not decode them itself: with a dPMR voice decoder set in the config it hands the file to it (voice_*).",
        _VOICED,
    ),
    "ber_est": value(
        "fraction",
        "Signalling disagreement rate over the frame sync words, the colour code and the control channel, header "
        "and end blocks whose CRC passed. Never the voice bits.",
    ),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers (the header and the end frame count one each)."),
    "ber_errors": value("bits", "Total signalling disagreements counted."),
    **{
        f"dpmr_{part}_{field}": value(unit, f"{part} {meaning}")
        for part in BER_PARTS
        for field, unit, meaning in (
            ("errors", "bits", "disagreements counted."),
            ("bits", "bits", "bits checked."),
            ("excluded", "blocks", "blocks excluded after a failed CRC."),
        )
        if field != "excluded" or part not in ("sync", "colour")
    },
    **voice_hook.values_declared("dpmr"),
}
UNITS = units(VALUES)
FRAMES_LAYOUT = (
    "10-byte records, one per 20 ms vocoder frame: a status byte (0 received, 1 erasure: the frame was not found or "
    "carried data, and the payload is zero) then the frame's 72 bits, MSB first, as they are on air; no vocoder FEC "
    "or de-interleave is applied."
)
ERASURE = b"\x01" + bytes(9)
# What the frame search hands on when only the plain RRC comparison found dPMR: the key-up is identified, with no
# frame, ID or error figure, since none was read through the standard filter.
UNREAD: dict = {"frames": [], "unread": True}
VIEW_NOTE = (
    "The headline view is the standard dPMR receive filter (root-raised cosine alpha 0.2 times x/sin(x)): "
    "a transmitter that follows the standard reads +-1050 Hz outer and +-350 Hz inner there."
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
    "This is dPMR, but it could not be read through the standard receive filter: no frame passed its checks there. "
    "The plain RRC comparison found {frames} frames. The standard counts are zero, there is no error estimate and "
    "no voice was taken. This transmitter looks off standard."
)
UNREAD_REASON = "The standard receive filter read no dPMR frames, so no voice was taken."
VIEWS = ("spec", "plain_rrc")
TIE_OPEN = 0.03  # eye-open difference under which two views count as equally open (the standard wins)
MIN_SHAPING_SNR_DB = 6.0  # under this neither eye says anything about the shape
DATA_REASON = "The call carries data ({mode}), not voice."
NONSTANDARD_REASON = "The call is not marked as standard content: its voice is not handed to the decoder."
NONSTANDARD_NOTE = (
    "The version field reads {version}, not 0 (standard content). That is where a maker's scrambling or encryption "
    "sits, so the frames file may hold scrambled voice and was not handed to the decoder."
)
VOICE_PAYLOAD_OFFSET_S = 48 / BAUD  # the sync word or colour code and the control channel come first
FRAME_S = dpmr.FRAME_DIBITS / BAUD


def voice_frames(found: dict, instants: np.ndarray) -> dict | None:
    """Collect the vocoder records over the slots a payload frame was expected in (`found["span"]`: from the header
    to the end frame where they were read), filling lost frames with erasures."""
    voiced = [f for f in found["frames"] if any(v is not None for v in f["voice"])]
    if not voiced:
        return None
    by_index = {f["index"]: f for f in found["frames"]}
    out = bytearray()
    records = []
    first, last = found["span"]
    for index in range(first, last + 1):
        frame = by_index.get(index)
        for slot, packed in enumerate(frame["voice"] if frame else [None] * 4):
            out += ERASURE if packed is None else b"\x00" + packed
            offset = (index - first) * FRAME_S
            kind = "received" if packed is not None else ("lost" if frame is None else "non_voice")
            records.append((offset + slot * framed_voice.FRAME_S, kind))
    return {
        "data": bytes(out),
        "frames": len(out) // 10,
        "erasures": sum(1 for i in range(0, len(out), 10) if out[i] == 1),
        "t0": float(instants[min(found["span_start"], len(instants) - 1)]) / dsp.F4,
        "records": records,
    }


def write_frames(voice: dict, n: int, folder: Path) -> None:
    """Write `{n}.frames` and `{n}.json` (format `dpmr-ambe72-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "dpmr-ambe72-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "layout": FRAMES_LAYOUT,
        "record_t0_s": [round(voice["t0"] + VOICE_PAYLOAD_OFFSET_S + offset, 7) for offset, _ in voice["records"]],
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


def _percent(errors: int, bits: int) -> str:
    return f"{100 * errors / bits:.2f} %" if bits else "no estimate"


class DpmrAnalyser(FramedFskAnalyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS
    voice_count_key = "dpmr_voice_frames"

    def clock_candidates(self, x: np.ndarray, sample_rate: int, *, expect: bool = False):
        line = clock_line(x, sample_rate, BAUD, RATE_TOLERANCE_HZ)
        found = line >= MIN_LINE
        if not found and not expect:
            # A standard pulse can bury the clock on the raw discriminator (the DM-32UV's does). Look again through
            # each receive filter, against a local median since most of the usual band is now in the stopband.
            # The raw line is still what is reported, and the frame grid and a CRC still have to follow.
            for plain in (False, True):
                filtered = signal.fftconvolve(x, rx_taps(sample_rate // BAUD, plain=plain), mode="same")
                if (
                    clock_line(filtered, sample_rate, BAUD, RATE_TOLERANCE_HZ, band=(0.9 * BAUD, 1.1 * BAUD))
                    >= MIN_LINE
                ):
                    found = True
                    break
        return (None if found else Skipped(NO_CLOCK)), ([(BAUD, line)] if found or expect else [])

    @staticmethod
    def clock_reading(clock, sample_rate, reading):
        _, line = reading
        measured = dsp.sym_rate(clock, sample_rate)[0]
        if abs(measured - BAUD) > RATE_TOLERANCE_HZ:
            measured = float(BAUD) if line >= MIN_LINE else None
        return measured, line

    @staticmethod
    def has_voice(over):
        return over.found is not UNREAD and any(v is not None for frame in over.found["frames"] for v in frame["voice"])

    @staticmethod
    def verified_sync(over):
        return True  # `dpmr.inspect` returns frames only when a header or control channel CRC passed

    @staticmethod
    def eye_pick(spec: dict, plain: dict) -> str:
        """The view with the more open eye; within `TIE_OPEN` it is the standard's."""
        gap = plain["view"][0]["eye_open"] - spec["view"][0]["eye_open"]
        return "plain_rrc" if gap > TIE_OPEN else "spec"

    def sync_eye(self, full, core, candidates, *, fit):
        if not candidates:
            return None
        tried = {}
        for name in VIEWS:
            rx = rx_taps(SPS, plain=name == "plain_rrc")
            view = self.fit_matched_eye(core, rx, sps=SPS)
            if view is not None:
                levels, instants = dsp.slice_symbols(full, rx, view[0]["slope"], SPS, fit=fit)
                found = dpmr.inspect(to_dibits(levels))
                tried[name] = {"view": view, "instants": instants, "levels": levels, "found": found}
        if "spec" not in tried:
            return None
        spec, plain = tried["spec"], tried.get("plain_rrc")
        shape = None
        if plain is not None:
            shape = self.eye_pick(spec, plain)
            best = tried[shape]["view"][0]
            margin = abs(spec["view"][0]["eye_open"] - plain["view"][0]["eye_open"])
            if best["eye_snr_db"] < MIN_SHAPING_SNR_DB or best["eye_open"] < 0.2 or margin <= TIE_OPEN:
                shape = None
        # Everything reported is read through the standard filter. The plain RRC reading is kept beside it as a
        # comparison, and only decides one thing: whether a key-up the standard filter cannot read is dPMR at all.
        found, compared = spec["found"], plain["found"] if plain is not None else None
        unread = found is None and compared is not None
        shaping = {
            "shape": shape,
            "compared": compared,
            "unread": unread,
            **{name: tried[name]["view"][0] for name in tried},
        }
        return FrameSync(
            spec["view"], spec["instants"], UNREAD if unread else found, len(spec["levels"]), SPS, None, shaping
        )

    @staticmethod
    def write_over_frames(voice, n, folder, acquisition):
        write_frames(voice, n, folder)

    def describe_voice(self, over):
        if over.found is None:
            return framed_voice.VoiceOver(over, reason="No dPMR frame sync was found.")
        if over.found is UNREAD:
            return framed_voice.VoiceOver(over, reason=UNREAD_REASON)
        found = over.found
        instants = over.keyup_instants()

        def at(dibit: int) -> float:
            return float(instants[min(dibit, len(instants) - 1)]) / dsp.F4

        signals = [
            (at(frame["start"]), at(frame["start"]) + FRAME_S)
            for frame in found["frames"]
            if all(v is None for v in frame["voice"])
        ]
        first = found["frames"][0]["start"] if found["frames"] else None
        last = at(found["frames"][-1]["start"]) + FRAME_S if found["frames"] else None
        if found["header"] is not None:
            start = at(found["header"]["start"])
            signals.append((start, start + dpmr.HEADER_DIBITS / BAUD))
            first = found["header"]["start"] if first is None else min(first, found["header"]["start"])
            last = max(last or 0.0, start + dpmr.HEADER_DIBITS / BAUD)
        if found["end"] is not None:
            start = at(found["end"]["start"])
            signals.append((start, start + dpmr.END_DIBITS / BAUD))
            last = max(last or 0.0, start + dpmr.END_DIBITS / BAUD)
        output = framed_voice.VoiceOver(
            over,
            payload_offset_s=VOICE_PAYLOAD_OFFSET_S,
            signalling=sorted(signals),
            rf_bounds=(at(first), last),
        )
        if found["mode"] not in dpmr.VOICE_MODES:
            output.reason = DATA_REASON.format(mode=dpmr.MODES.get(found["mode"], f"mode {found['mode']}"))
        elif not self.has_voice(over):
            output.reason = "No dPMR voice frames were found."
        else:
            output.voice = voice_frames(found, instants)
            if found["version"] != 0:
                output.reason = NONSTANDARD_REASON
                output.note = NONSTANDARD_NOTE.format(version=found["version"])
        return output

    @staticmethod
    def add_shaping(values, notes, shaping, found) -> None:
        """Which transmit shape the eye matches, and the plain RRC comparison beside the standard reading."""
        if shaping is None:
            return
        if shaping["shape"] is not None:
            values["dpmr_shaping"] = shaping["shape"]
        plain = shaping.get("plain_rrc")
        if plain is not None:
            values.update(
                dpmr_eye_margin=_clean(abs(plain["eye_open"] - shaping["spec"]["eye_open"]), 3),
                plain_rrc_outer_hz=_clean(plain["outer_hz"], 1),
                plain_rrc_inner_hz=_clean(plain["inner_hz"], 1),
                plain_rrc_eye_snr_db=_clean(plain["eye_snr_db"], 1),
                plain_rrc_eye_open=_clean(plain["eye_open"], 3),
            )
        compared = shaping["compared"]
        values["plain_rrc_frames"] = len(compared["frames"]) if compared else 0
        if compared:
            parts = compared["ber_parts"]
            errors, bits, _ = compared["ber"]
            values.update(
                plain_rrc_frames_expected=compared["slots"],
                plain_rrc_cch_ok=parts["cch"][1] // 72,
                plain_rrc_cch_failed=parts["cch"][2],
                plain_rrc_header_ok=parts["header"][1] // 120,
                plain_rrc_end_ok=parts["end"][1] // 36,
                plain_rrc_ber_est=_clean(errors / bits, 5) if bits else None,
                plain_rrc_ber_errors=errors,
                plain_rrc_ber_bits=bits,
                plain_rrc_colour_code=(compared["colour"] or {}).get("hex"),
                plain_rrc_called_id=None if compared["called"] is None else f"0x{compared['called']:06X}",
                plain_rrc_own_id=None if compared["own"] is None else f"0x{compared['own']:06X}",
            )
        if found is UNREAD:
            notes.append(UNREAD_NOTE.format(frames=len(compared["frames"])))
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

    @staticmethod
    def frame_counts(found, values):
        frames = found["frames"]
        colour = found["colour"] or {}
        parts = found["ber_parts"]
        values.update(
            dpmr_frames=len(frames),
            dpmr_frames_expected=found["slots"],
            dpmr_frame_share=_clean(len(frames) / found["slots"], 3) if found["slots"] else None,
            dpmr_start_known=found["start_known"],
            dpmr_end_known=found["end_known"],
            dpmr_colour_code=colour.get("hex"),
            dpmr_colour_number=colour.get("number"),
            dpmr_colour_group=colour.get("group"),
            dpmr_colour_codes_seen=found["colours_seen"],
            dpmr_header_ok=parts["header"][1] // 120,
            dpmr_cch_ok=parts["cch"][1] // 72,
            dpmr_cch_failed=parts["cch"][2],
            dpmr_end_ok=parts["end"][1] // 36,
        )

    def protocol_results(self, found, values, notes, say):
        if found["colours_seen"] > 1:
            notes.append(
                f"{found['colours_seen']} different colour codes were each read more than once in this key-up."
            )
        lost = found["slots"] - len(found["frames"])
        if lost > 0:
            notes.append(f"{lost} of {found['slots']} expected frames were not found.")
        edges = [
            name for name, known in (("header", found["start_known"]), ("end frame", found["end_known"])) if not known
        ]
        if edges:
            where = {"header": "before the first frame found", "end frame": "after the last frame found"}
            notes.append(
                f"The {' and the '.join(edges)} {'was' if len(edges) == 1 else 'were'} not read, so frames lost "
                f"{' or '.join(where[name] for name in edges)} cannot be counted: the frame count is a minimum."
            )
        group = (found["colour"] or {}).get("group")
        kinds = set()
        for name in ("called", "own"):
            if found[name] is not None:
                read = dpmr.address(found[name], group)
                values[f"dpmr_{name}_id"] = read["raw"]
                values[f"dpmr_{name}"] = read["text"]
                kinds.add(read["kind"])
        if kinds:
            values["dpmr_addressing"] = kinds.pop() if len(kinds) == 1 else "unknown"
            if values["dpmr_addressing"] == "unknown":
                notes.append("The IDs do not fit one addressing form: read the raw values.")
        values.update(
            dpmr_ids_from=found["ids_from"],
            dpmr_mode=dpmr.MODES.get(found["mode"], f"reserved ({found['mode']})"),
            dpmr_format=dpmr.FORMATS.get(found["format"], f"reserved ({found['format']})"),
            dpmr_version=found["version"],
            dpmr_emergency=found["emergency"],
        )
        heads = [block for block in (found["header"]["hi"] if found["header"] else []) if block["ok"]]
        if heads:
            kind = heads[0]["type"]
            values["dpmr_header_type"] = dpmr.HEADER_TYPES.get(kind, f"reserved ({kind})")
        else:
            notes.append("No header passed its CRC: the IDs, mode and format come from the control channel alone.")
        errors, bits, counted = found["ber"]
        values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
        values["ber_errors"] = errors
        for name in BER_PARTS:
            wrong, total, excluded = found["ber_parts"][name]
            values[f"dpmr_{name}_errors"] = wrong
            values[f"dpmr_{name}_bits"] = total
            if name not in ("sync", "colour"):
                values[f"dpmr_{name}_excluded"] = excluded
        if errors or any(part[2] for part in found["ber_parts"].values()):
            notes.append("BER measures signalling code disagreements. The transmitted bits alone can cause them.")
        failed = sum(part[2] for part in found["ber_parts"].values())
        if failed:
            notes.append(
                f"BER is a lower bound: {failed} block{'' if failed == 1 else 's'} failed the CRC and "
                f"{'is' if failed == 1 else 'are'} outside the estimate, and those hold the most errors."
            )
        share = values["dpmr_frame_share"]
        if share is not None and share < 0.8:
            notes.append(
                f"BER covers {len(found['frames'])} of {found['slots']} frames. Missing frames are outside the estimate."
            )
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
            notes = self.diagnostic_notes(skipped, "An eye fit is needed to search for dPMR frame sync.")
            notes.extend([NO_EYE, *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say)
        matched_view, found = over.sync.matched_view, over.found
        if found is None and not expect:
            return Skipped(NO_SYNC)
        say(0.5)
        matched, _, symbols = matched_view
        try:
            views = self.fit_synced_views(core, matched_view, "dpmr", sps=SPS)
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(measured, line, offset, analysed_s)
            values.update(dpmr_frames=len(found["frames"]) if found else 0, eye_snr_db=_clean(matched["eye_snr_db"], 1))
            sync_note = "dPMR frame sync was found." if found else "No dPMR frame sync was found."
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend(["The raw eye could not be fitted.", *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say, sync=found is not None)
        values = self.clock_values(measured, line, offset, matched, analysed_s)
        values.update(self.eye_values(matched, views["raw"][0]))
        notes = [VIEW_NOTE, *self.capture_notes(capped, near_gap)]
        self.add_shaping(values, notes, over.sync.shaping, found)
        self.add_reliability(values, notes, matched)
        self.add_nominal(values, dpmr.NOMINAL_HZ)
        if found is UNREAD:
            # dPMR by the plain RRC comparison alone: identified, with nothing read through the standard filter.
            values.update(
                sync=True,
                dpmr_standard_read=False,
                dpmr_frames=0,
                dpmr_frames_expected=0,
                dpmr_frame_share=None,
                dpmr_header_ok=0,
                dpmr_cch_ok=0,
                dpmr_cch_failed=0,
                dpmr_end_ok=0,
            )
        elif found is not None:
            values["dpmr_standard_read"] = True
            self.frame_counts(found, values)
        self.compare_nominal(values, matched)
        if found is UNREAD:
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "dPMR frame sync was found through plain RRC only."))
        elif found is not None:
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "dPMR frame sync was found."))
            self.protocol_results(found, values, notes, say)
        else:
            values.update(sync=False, dpmr_frames=0)
            notes.extend(self.diagnostic_notes(skipped, "No dPMR frame sync was found."))
        return self.finish_synced(views, symbols, values, notes, say, sps=SPS)


def gate(audio: KeyAudio) -> tuple[Skipped | None, list[tuple[int, float]], int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, the 2400 Bd clock
    as `[(2400, raw line)]` or nothing, the samples inside the cap)."""
    return DpmrAnalyser(digital_options.DEFAULT_MAX_ANALYSED_S).select_clocks(audio)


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
    """Gate the key-up (a 2400 Bd clock, then dPMR frame sync on the frame grid and a CRC that passes), then measure
    it. Returns `Skipped` or the result. With `expect`, a valid clock can produce an eye without frame sync.

    `frames_dir` is where the vocoder frames file goes (`{n}.frames` and `{n}.json`); None writes nothing. `decoder`
    is the config's `decoders.dpmr`: when it is set and a frames file was written, the owner's program decodes the
    voice from it into `voice_dir` (`k{n:02d}-voice.wav`)."""
    return DpmrAnalyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        progress=progress,
        expect=expect,
        n=n,
        voice_dir=voice_dir,
        frames_dir=frames_dir,
        decoder=decoder,
    )
