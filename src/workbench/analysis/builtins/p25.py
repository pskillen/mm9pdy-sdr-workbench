"""Key-up-scope built-in: P25 Phase 1 C4FM (eye, levels, frames, link control and IMBE voice). See p25.md."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from workbench.analysis import voice_hook
from workbench.analysis.builtins import fsk4 as eye4
from workbench.analysis.builtins.fsk4 import Skipped, _clean
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import fsk4 as dsp
from workbench.dsp import p25

NAME = "p25"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

VIEWS = (("raw", None), ("c4fm", "rx"))
NO_SYNC = "a 4800 Bd signal with no P25 frame sync"
SUMMARY = (
    "Measures a P25 Phase 1 (C4FM) key-up: eye and levels, NAC, frame counts, talkgroup and unit IDs, encryption, a "
    "BER estimate and the IMBE voice frames, decoded when you set your own decoder."
)
OPTIONS = ()
_TRUSTED = "the eye is open enough to trust the decisions"
_LC = "a link control word was read"
_CRYPTO = "an HDU or LDU2 was read"
_VOICED = "the key-up has voice frames (LDU1 or LDU2)"
VALUES = {
    "symbol_rate_hz": value("Hz", "Measured symbol clock (4800 on a correct transmitter)."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the C4FM eye was fitted on."),
    "analysed_s": value("s", "How much of the key-up was analysed (at most 10 s)."),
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
    "The headline view is the C4FM receive filter (integrate over one symbol): an ideal transmitter reads +-1800 Hz "
    "outer and +-600 Hz inner there."
)
ENCRYPTED_REASON = "The call is encrypted: its voice is not handed to the decoder."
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
    crypto = [(f["ok"], f["algid"], f["kid"]) for f in frames if "algid" in f]
    if crypto:
        trusted = [item[1:] for item in crypto if item[0]] or [item[1:] for item in crypto]
        algid, kid = _common(trusted)
        values.update(p25_encrypted=algid != p25.ALGID_CLEAR, p25_algid=algid, p25_kid=kid)
    return values, notes


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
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
    say = progress or (lambda frac: None)
    skipped, rate, line, n_cap = eye4.gate(audio)
    if skipped is not None:
        return skipped
    capped = n_cap < len(audio.core_freq) or audio.truncated_s is not None
    bb = audio.bb[audio.a0 : audio.a0 + min(n_cap + 1, audio.a1 - audio.a0)]
    analysed_s = len(bb) / audio.rate
    say(0.0)
    offset, full = dsp.front_end(bb)
    core = full[dsp.TRIM : -dsp.TRIM]
    rx = p25.rx_taps(dsp.SPS)
    try:
        matched_view = dsp.eye(core, None, taps=rx)
    except ValueError:
        return Skipped(NO_SYNC)
    slope = matched_view[0]["slope"]
    say(0.3)
    levels, instants = dsp.slice_symbols(full, rx, slope)
    found = p25.inspect(p25.to_dibits(levels))
    if not found["frames"]:
        return Skipped(NO_SYNC)
    say(0.5)
    views = {"raw": dsp.eye(core, None, slope), "c4fm": matched_view}
    matched, _, symbols = matched_view
    reliable, reason = eye4.reliability(matched["eye_snr_db"])
    nominal_outer, nominal_inner = p25.NOMINAL_HZ
    values: dict = {
        "symbol_rate_hz": _clean(rate, 2),
        "symbol_line": _clean(line, 1),
        "carrier_offset_hz": _clean(offset, 1),
        "symbols": matched["symbols"],
        "analysed_s": _clean(analysed_s, 3),
        "outer_hz": _clean(matched["outer_hz"], 1),
        "inner_hz": _clean(matched["inner_hz"], 1),
        "ratio": _clean(matched["ratio"], 4),
        "eye_snr_db": _clean(matched["eye_snr_db"], 1),
        "eye_open": _clean(matched["eye_open"], 3),
        "eye_open_raw": _clean(views["raw"][0]["eye_open"], 3),
        "decisions_reliable": reliable,
        "decisions_reason": reason,
        "nominal_outer_hz": nominal_outer,
        "nominal_inner_hz": nominal_inner,
    }
    notes: list[str] = [VIEW_NOTE]
    if capped:
        notes.append(f"Only the first {eye4.MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append(eye4.GAP_NOTE)
    if abs(rate - dsp.BAUD) > 0.1:
        notes.append(f"The symbol clock reads {rate:.2f} Hz, not 4800: the transmitter or the dongle clock is off.")
    if reason:
        notes.append(reason)
    else:
        values["outer_vs_nominal_pct"] = _clean((matched["outer_hz"] / nominal_outer - 1) * 100, 1)
        values["inner_vs_nominal_pct"] = _clean((matched["inner_hz"] / nominal_inner - 1) * 100, 1)
    frame_values, frame_notes = _frame_values(found, len(levels))
    values.update(frame_values)
    notes.extend(frame_notes)
    errors, bits, counted = found["ber"]
    values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
    if values["p25_frame_share"] is not None and values["p25_frame_share"] < 0.8:
        notes.append(f"BER covers {counted} of about {values['p25_frames_expected']} frames; the true rate is higher.")
    elif bits < 2000:
        notes.append(f"BER covers only {bits} bits, so the rate is coarse.")
    say(0.7)
    voice = voice_frames(found["frames"], instants)
    if voice is not None:
        values["p25_imbe_frames"] = voice["frames"]
        if frames_dir is not None and n:
            write_frames(voice, n, frames_dir)
            if values.get("p25_encrypted"):
                note = ENCRYPTED_NOTE.format(algid=values["p25_algid"])
                notes.append(note)
                if decoder:
                    values.update(voice_decoded=False, voice_reason=ENCRYPTED_REASON)
            elif decoder:
                voice_values, voice_notes = voice_hook.decode(
                    "p25", decoder, frames_dir / f"{n}.frames", n, voice_dir, capped
                )
                values.update(voice_values)
                notes.extend(voice_notes)
    radius = dsp.view_radius(views["raw"][0]["levels_hz"])
    density, rows = [], []
    for name, (info, g, _) in views.items():
        density.append(
            {
                "name": name,
                "x0": -1.0,
                "dx": 1 / dsp.SPS,
                "y0": -radius,
                "dy": 2 * radius / dsp.DENSITY_ROWS,
                "counts": dsp.eye_density(g, info["instants"], radius),
            }
        )
        rows.append(
            [
                name,
                _clean(info["outer_hz"], 1),
                _clean(info["inner_hz"], 1),
                _clean(info["ratio"], 4),
                _clean(info["eye_snr_db"], 1),
                _clean(info["eye_open"], 3),
                *(_clean(v, 1) for v in info["levels_hz"]),
            ]
        )
    table = {
        "columns": [
            "view",
            "outer_hz",
            "inner_hz",
            "ratio",
            "eye_snr_db",
            "eye_open",
            "level_m3_hz",
            "level_m1_hz",
            "level_p1_hz",
            "level_p3_hz",
        ],
        "rows": rows,
    }
    centres, counts = dsp.histogram(symbols, radius)
    series = [{"name": "histogram", "unit": "symbols", "x_unit": "Hz", "x": centres, "y": counts}]
    say(1.0)
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values=values,
        units={key: unit for key, unit in UNITS.items() if key in values},
        series=series,
        table=table,
        density=density,
        notes=notes,
    )
