"""Key-up-scope built-in: P25 Phase 1 C4FM (eye, levels, frames, link control and IMBE voice). See p25.md."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from workbench.analysis import digital_options, framed_voice, voice_hook
from workbench.analysis.builtins.fsk4 import NO_EYE, SYNC_VALUE, Skipped, _clean
from workbench.analysis.declare import units, value
from workbench.analysis.framed_fsk import FramedFskAnalyser, FrameSync
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.dsp import fsk4 as dsp
from workbench.dsp import p25

NAME = "p25"
VERSION = "1.1.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

VIEWS = (("raw", None), ("c4fm", "rx"))
NO_SYNC = "a 4800 Bd signal with no P25 frame sync"
SUMMARY = (
    "Measures a P25 Phase 1 (C4FM) key-up: eye and levels, NAC, frame counts, talkgroup and unit IDs, encryption, a "
    "BER estimate and the IMBE voice frames, decoded when you set your own decoder."
)
OPTIONS = digital_options.OPTIONS
_TRUSTED = "the eye is open enough to trust the decisions"
_LC = "a link control word was read"
_CRYPTO = "an HDU or LDU2 was read"
_VOICED = "the key-up has voice frames (LDU1 or LDU2)"
VALUES = {
    "sync": SYNC_VALUE,
    "symbol_rate_hz": value("Hz", "Measured symbol clock (4800 on a correct transmitter)."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the C4FM eye was fitted on."),
    "analysed_s": digital_options.ANALYSED_S,
    "outer_hz": value("Hz", "Outer symbol deviation through the C4FM receive filter (1800 nominal)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the C4FM receive filter (600 nominal)."),
    "ratio": value("ratio", "Inner over outer deviation (0.333 nominal)."),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the C4FM eye."),
    "eye_open": value("fraction", "C4FM eye opening: 1 is fully open, 0 or below is closed."),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view."),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null."),
    "nominal_outer_hz": value("Hz", "P25's nominal outer deviation: 1800."),
    "nominal_inner_hz": value("Hz", "P25's nominal inner deviation: 600."),
    "outer_vs_nominal_pct": value("%", "Outer deviation against the nominal, in percent.", _TRUSTED),
    "inner_vs_nominal_pct": value("%", "Inner deviation against the nominal, in percent.", _TRUSTED),
    "plain_rrc_eye_open": value("fraction", "Eye opening through plain RRC with roll-off 0.2 for comparison."),
    "p25_nac": value(None, "The network access code (12 bits) most frames carry, as an integer (0x293 is 659)."),
    "p25_nacs_seen": value(None, "How many different NACs were read: 1 on a healthy over."),
    "p25_frames": value("frames", "Frames found: a frame sync whose NID passed its BCH check."),
    "p25_frames_expected": value(
        "frames", "Frames found plus the 180 ms voice frames that would fill the time no frame covers."
    ),
    "p25_frame_share": value("fraction", "Frames found over frames expected."),
    "p25_duid_counts": value(None, "Frames by kind: HDU, LDU1, LDU2, TDU, TDULC, TSBK, PDU."),
    "p25_voice_frames": value("frames", "LDU1 and LDU2 frames found (nine IMBE frames each)."),
    "p25_tsbk_opcodes": value(None, "The opcode of each trunking block (TSBK) whose CRC passed, in order."),
    "p25_call": value(None, "group or private, from the link control.", _LC),
    "p25_src": value(None, "The source unit ID (24 bits).", _LC),
    "p25_tgid": value(None, "The talkgroup of a group call, else null.", _LC),
    "p25_dst": value(None, "The destination unit of a private call, else null.", _LC),
    "p25_lc_ok": value(
        None,
        "True when the link control came from a word whose Reed-Solomon check passed; false when no word passed and "
        "the one shown may be wrong.",
        _LC,
    ),
    "p25_encrypted": value(None, "True when the algorithm ID is not 0x80 (clear).", _CRYPTO),
    "p25_algid": value(None, "The encryption algorithm ID (128 is clear).", _CRYPTO),
    "p25_kid": value(None, "The encryption key ID.", _CRYPTO),
    "p25_imbe_frames": value(
        "frames",
        "144-bit IMBE frames in the key-up's frames file (nine per voice frame), erasures included. The workbench "
        "does not decode them itself: with a P25 voice decoder set in the config it hands the file to it (voice_*).",
        _VOICED,
    ),
    "ber_est": value(
        "fraction",
        "Lower-bound bit error rate over the bits the spec's codes protect: frame sync, NID (BCH), the Hamming and "
        "Golay words and the TSBK trellis. Never the voice bits.",
    ),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers."),
    **voice_hook.values_declared("p25"),
}
UNITS = units(VALUES)
FRAMES_LAYOUT = (
    "19-byte records, one per 20 ms IMBE frame: a status byte (0 received, 1 erasure: the voice frame was not found "
    "and the payload is zero) then the frame's 144 bits as they are on air, MSB first, the status symbols removed; "
    "no vocoder FEC or de-interleave is applied."
)
ERASURE = b"\x01" + bytes(18)
VIEW_NOTE = (
    "The headline view is the C4FM receive filter (2880 Hz low pass and one-symbol integration): an ideal transmitter reads +-1800 Hz "
    "outer and +-600 Hz inner there."
)
ENCRYPTED_REASON = "The call is encrypted: its voice is not handed to the decoder."
# The first IMBE payload starts this long after its LDU sync.
VOICE_PAYLOAD_OFFSET_S = 0.011875
ENCRYPTED_NOTE = "The call is encrypted (algorithm ID 0x{algid:02X}): the frames file holds cipher text and was not handed to the decoder."


def voice_frames(frames: list[dict], instants: np.ndarray) -> dict | None:
    """The key-up's IMBE frames file: `{"data", "frames", "erasures", "t0"}`, or None without a voice frame. Nine
    records per LDU; an LDU missing between two found ones is nine erasures, so the time stays right."""
    voiced = [f for f in frames if f["kind"] in ("LDU1", "LDU2") and f["complete"]]
    if not voiced:
        return None
    out = bytearray()
    previous = None
    for frame in voiced:
        if previous is not None:
            missing = max(round((frame["start"] - previous) / p25.FRAME_DIBITS["LDU1"]) - 1, 0)
            out += ERASURE * 9 * missing
        previous = frame["start"]
        for packed in frame["voice"]:
            out += b"\x00" + packed
    return {
        "data": bytes(out),
        "frames": len(out) // 19,
        "erasures": sum(1 for i in range(0, len(out), 19) if out[i] == 1),
        "t0": float(instants[voiced[0]["start"]]) / dsp.F4,
        "records": [
            (index * framed_voice.FRAME_S, "lost" if out[byte] else "received")
            for index, byte in enumerate(range(0, len(out), 19))
        ],
    }


def write_frames(voice: dict, n: int, folder: Path) -> None:
    """Write `{n}.frames` and `{n}.json` (format `p25-imbe144-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "p25-imbe144-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "layout": FRAMES_LAYOUT,
        "record_t0_s": [round(voice["t0"] + VOICE_PAYLOAD_OFFSET_S + offset, 7) for offset, _ in voice["records"]],
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


def _common(items: list):
    return Counter(items).most_common(1)[0][0] if items else None


def _frame_values(found: dict, total_dibits: int) -> tuple[dict, list[str]]:
    frames = found["frames"]
    kinds = Counter(frame["kind"] for frame in frames)
    covered = sum(p25.FRAME_DIBITS.get(frame["kind"], 0) for frame in frames)
    span = total_dibits - frames[0]["start"]
    expected = len(frames) + max(round((span - covered) / p25.FRAME_DIBITS["LDU1"]), 0)
    values: dict = {
        "p25_nac": found["nac"],
        "p25_nacs_seen": found["nacs_seen"],
        "p25_frames": len(frames),
        "p25_frames_expected": expected,
        "p25_frame_share": _clean(len(frames) / expected, 3),
        "p25_duid_counts": dict(sorted(kinds.items())),
        "p25_voice_frames": kinds["LDU1"] + kinds["LDU2"],
        "p25_tsbk_opcodes": [b["opcode"] for f in frames for b in f.get("blocks", []) if b["ok"]],
    }
    notes = []
    if found["nacs_seen"] > 1:
        notes.append(f"{found['nacs_seen']} different NACs were read in this key-up.")
    words = [(f["ok"], f["lc"]) for f in frames if f.get("lc") and f["lc"]["call"]]
    good = [lc for ok, lc in words if ok]
    if words:
        lc = _common([json.dumps(lc, sort_keys=True) for lc in (good or [lc for _, lc in words])])
        lc = json.loads(lc)
        values.update(
            p25_call=lc["call"], p25_src=lc["src"], p25_tgid=lc["tgid"], p25_dst=lc["dst"], p25_lc_ok=bool(good)
        )
        if not good:
            notes.append("No link control word passed its Reed-Solomon check: the IDs shown may be wrong.")
    values.update(_crypto_values(frames))
    return values, notes


def _crypto_values(frames):
    crypto = [(f["ok"], f["algid"], f["kid"]) for f in frames if "algid" in f]
    if not crypto:
        return {}
    trusted = [item[1:] for item in crypto if item[0]] or [item[1:] for item in crypto]
    algid, kid = _common(trusted)
    return {"p25_encrypted": algid != p25.ALGID_CLEAR, "p25_algid": algid, "p25_kid": kid}


class P25Analyser(FramedFskAnalyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS
    voice_count_key = "p25_imbe_frames"

    def sync_eye(self, full, core, clocks, *, fit):
        rx = p25.matched_taps(dsp.SPS)
        matched_view = self.fit_matched_eye(core, rx)
        if matched_view is None:
            return None
        levels, instants = dsp.slice_symbols(full, rx, matched_view[0]["slope"], fit=fit)
        found = p25.inspect(p25.to_dibits(levels))
        symbols = len(levels) if fit is None else int(np.searchsorted(instants, fit.stop))
        return FrameSync(matched_view, instants, found if found["frames"] else None, symbols)

    @staticmethod
    def has_voice(over):
        return any(f["kind"] in ("LDU1", "LDU2") and f["complete"] for f in over.found["frames"])

    @staticmethod
    def verified_sync(over):
        return any(f["nid_errors"] == 0 and f["complete"] for f in over.found["frames"])

    @staticmethod
    def write_over_frames(voice, n, folder, acquisition):
        write_frames(voice, n, folder)

    def describe_voice(self, over):
        if over.found is None:
            return framed_voice.VoiceOver(over, reason="No P25 frame sync with a valid NID was found.")
        instants = over.keyup_instants()
        frames = over.found["frames"]
        signals = []
        last_end = 0.0
        for frame in frames:
            start = float(instants[frame["start"]]) / dsp.F4
            last_end = start + p25.FRAME_DIBITS.get(frame["kind"], 57) / dsp.BAUD
            if frame["complete"] and frame["kind"] not in ("LDU1", "LDU2"):
                signals.append((start, last_end))
        voice = voice_frames(frames, instants)
        crypto = _crypto_values(frames)
        if voice is None:
            reason = "No complete P25 voice frames were found."
        else:
            reason = ENCRYPTED_REASON if crypto.get("p25_encrypted") else None
        note = ENCRYPTED_NOTE.format(algid=crypto["p25_algid"]) if voice and reason else None
        bounds = float(instants[frames[0]["start"]]) / dsp.F4, last_end
        return framed_voice.VoiceOver(over, voice, reason, note, VOICE_PAYLOAD_OFFSET_S, signals, bounds)

    def protocol_results(self, found, symbol_count, values, notes, say):
        frame_values, frame_notes = _frame_values(found, symbol_count)
        values.update(frame_values)
        notes.extend(frame_notes)
        errors, bits, counted = found["ber"]
        values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
        if values["p25_frame_share"] is not None and values["p25_frame_share"] < 0.8:
            notes.append(
                f"BER covers {counted} of about {values['p25_frames_expected']} frames; the true rate is higher."
            )
        elif bits < 2000:
            notes.append(f"BER covers only {bits} bits, so the rate is coarse.")
        say(0.7)

    def project(self, over, audio, analysed_s, capped, near_gap, expect, say):
        skipped, rate, line, offset, core = over.clock_skip, over.rate, over.line, over.offset, over.core
        if core is None:
            if not expect:
                return skipped
            return self.short_diagnostic(skipped, round(analysed_s * audio.rate), audio, near_gap, say)
        if over.sync is None:
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(rate, line, offset, analysed_s)
            notes = self.diagnostic_notes(skipped, "An eye fit is needed to search for P25 frame sync.")
            notes.extend([NO_EYE, *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say)
        matched_view, found = over.sync.matched_view, over.found
        if not found and not expect:
            return Skipped(NO_SYNC)
        say(0.5)
        matched, _, symbols = matched_view
        try:
            views = self.fit_synced_views(core, matched_view, "c4fm")
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(rate, line, offset, analysed_s)
            values.update(p25_frames=len(found["frames"]) if found else 0, eye_snr_db=_clean(matched["eye_snr_db"], 1))
            sync_note = "P25 frame sync was found." if found else "No P25 frame sync with a valid NID was found."
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend(["The raw eye could not be fitted.", *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say, sync=bool(found))
        nominal_outer, nominal_inner = p25.NOMINAL_HZ
        values = self.clock_values(rate, line, offset, matched, analysed_s)
        values.update(self.eye_values(matched, views["raw"][0]))
        notes = [VIEW_NOTE, *self.capture_notes(capped, near_gap, clock_rate=rate)]
        self.add_reliability(values, notes, matched)
        self.add_nominal(values, (nominal_outer, nominal_inner))
        self.compare_nominal(values, matched)
        if found:
            plain = self.fit_matched_eye(core, dsp.rrc_taps(0.2))
            if plain is not None:
                values["plain_rrc_eye_open"] = _clean(plain[0]["eye_open"], 3)
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "P25 frame sync with a valid NID was found."))
            self.protocol_results(found, over.sync.symbols, values, notes, say)
        else:
            values.update(sync=False, p25_frames=0)
            notes.extend(self.diagnostic_notes(skipped, "No P25 frame sync with a valid NID was found."))
        return self.finish_synced(views, symbols, values, notes, say)


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    expect: bool = False,
    progress=None,
    n: int | None = None,
    voice_dir: Path | None = None,
    frames_dir: Path | None = None,
    decoder: dict | None = None,
) -> dict | Skipped:
    """Gate the key-up (a 4800 Bd clock, then a P25 frame sync), then measure it. Returns `Skipped` or the result.

    `frames_dir` is where the IMBE frames file goes (`{n}.frames` and `{n}.json`); None writes nothing. `decoder` is
    the config's `decoders.p25` (`{"argv", "timeout_s"}`): when it is set and a frames file was written, the owner's
    program decodes the voice from it into `voice_dir` (`k{n:02d}-voice.wav`)."""
    return P25Analyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        expect=expect,
        progress=progress,
        n=n,
        voice_dir=voice_dir,
        frames_dir=frames_dir,
        decoder=decoder,
    )
