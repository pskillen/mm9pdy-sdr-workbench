"""Key-up-scope built-in: NXDN 4-level FSK, NXDN48 and NXDN96 (eye, levels, frames, call and voice frames). See
nxdn.md."""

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
from workbench.dsp import nxdn
from workbench.dsp.fm import clock_line

NAME = "nxdn"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

RATES = (48, 96)
NO_CLOCK = "no 2400 or 4800 Bd symbol clock"
NO_SYNC = "no NXDN frame sync"
SUMMARY = (
    "Measures an NXDN key-up (NXDN48 or NXDN96): eye and levels, RAN, frame counts, the call's unit and group IDs, "
    "cipher type, a BER estimate and the AMBE+2 voice frames, decoded when you set your own decoder."
)
OPTIONS = ()
_TRUSTED = "the eye is open enough to trust the decisions"
_CALL = "a call message (VCALL or TX_REL) was read"
_VOICED = "an NXDN48 key-up has voice frames"
VALUES = {
    "nxdn_rate": value(None, "48 (2400 symbols/s, 6.25 kHz channel) or 96 (4800 symbols/s, 12.5 kHz channel)."),
    "symbol_rate_hz": value("Hz", "Measured symbol clock: the strongest line near 2400 or 4800."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the eye was fitted on."),
    "analysed_s": value("s", "How much of the key-up was analysed (at most 10 s)."),
    "outer_hz": value("Hz", "Outer symbol deviation through the NXDN receive filter (1050 or 2400 nominal)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the NXDN receive filter (350 or 800 nominal)."),
    "ratio": value("ratio", "Inner over outer deviation (0.333 nominal)."),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the NXDN eye."),
    "eye_open": value("fraction", "NXDN eye opening: 1 is fully open, 0 or below is closed."),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view."),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null."),
    "nominal_outer_hz": value("Hz", "The rate's nominal outer deviation: 1050 (NXDN48) or 2400 (NXDN96)."),
    "nominal_inner_hz": value("Hz", "The rate's nominal inner deviation: 350 or 800."),
    "outer_vs_nominal_pct": value("%", "Outer deviation against the nominal, in percent.", _TRUSTED),
    "inner_vs_nominal_pct": value("%", "Inner deviation against the nominal, in percent.", _TRUSTED),
    "nxdn_frames": value("frames", "Frames found: a frame sync word on the frame grid with a LICH that passes."),
    "nxdn_frames_expected": value("frames", "Frame slots from the first frame found to the last."),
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
        "Lower-bound bit error rate over the bits the spec's codes protect: the frame sync word, the LICH and the "
        "SACCH and FACCH1 blocks whose CRC passed. Never the voice bits.",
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
VIEW_NOTE = (
    "The headline view is the NXDN receive filter (root-raised cosine alpha 0.2 and an integrate over one symbol): "
    "an ideal transmitter reads +-{outer:.0f} Hz outer and +-{inner:.0f} Hz inner there."
)
ENCRYPTED_REASON = "The call is encrypted: its voice is not handed to the decoder."
ENCRYPTED_NOTE = (
    "The call is encrypted ({cipher}): the frames file holds cipher text and was not handed to the decoder."
)
NXDN96_NOTE = (
    "NXDN96 voice is not handled: its voice frames are a different size, so no frames file is written and no decoder "
    "is run. The eye, levels and call are measured."
)


def voice_frames(found: dict, instants: np.ndarray) -> dict | None:
    """The key-up's AMBE+2 frames file: `{"data", "frames", "erasures", "t0"}`, or None without a voice frame. Four
    records per 192-symbol frame from the first frame with voice to the last: a half that carried a FACCH1, and a
    frame that was not found, are erasures, so the time stays right."""
    voiced = [f for f in found["frames"] if any(v is not None for v in f["voice"])]
    if not voiced:
        return None
    by_index = {f["index"]: f for f in found["frames"]}
    out = bytearray()
    for index in range(voiced[0]["index"], voiced[-1]["index"] + 1):
        frame = by_index.get(index)
        for packed in frame["voice"] if frame else [None] * 4:
            out += ERASURE if packed is None else b"\x00" + packed
    return {
        "data": bytes(out),
        "frames": len(out) // 10,
        "erasures": sum(1 for i in range(0, len(out), 10) if out[i] == 1),
        "t0": float(instants[voiced[0]["start"]]) / dsp.F4,
    }


def write_frames(voice: dict, n: int, folder: Path) -> None:
    """Write `{n}.frames` and `{n}.json` (format `nxdn-ambe72-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "nxdn-ambe72-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "rate": 48,
        "layout": FRAMES_LAYOUT,
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


def gate(audio: KeyAudio) -> tuple[Skipped | None, list[tuple[int, float]], int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, the rates whose
    clock line stands 10 times above the median as `(rate, line)`, strongest first, the samples inside the cap)."""
    x = audio.core_freq[: int(eye4.MAX_ANALYSED_S * audio.rate)]
    if len(x) < eye4.MIN_S * audio.rate:
        return Skipped(f"too short ({len(x) / audio.rate:.2f} s)"), [], len(x)
    lines = [(rate, clock_line(x, audio.rate, nxdn.SYMBOL_RATE[rate], eye4.RATE_TOLERANCE_HZ)) for rate in RATES]
    found = sorted((item for item in lines if item[1] >= eye4.MIN_LINE), key=lambda item: -item[1])
    if not found:
        return Skipped(NO_CLOCK), [], len(x)
    return None, found, len(x)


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
    """Gate the key-up (a 2400 or 4800 Bd clock, then NXDN frame sync words on a frame grid), then measure it.
    Returns `Skipped` or the result.

    `frames_dir` is where the AMBE+2 frames file goes (`{n}.frames` and `{n}.json`); None writes nothing. `decoder` is
    the config's `decoders.nxdn`: when it is set and a frames file was written, the owner's program decodes the voice
    from it into `voice_dir` (`k{n:02d}-voice.wav`)."""
    say = progress or (lambda frac: None)
    skipped, candidates, n_cap = gate(audio)
    if skipped is not None:
        return skipped
    capped = n_cap < len(audio.core_freq) or audio.truncated_s is not None
    bb = audio.bb[audio.a0 : audio.a0 + min(n_cap + 1, audio.a1 - audio.a0)]
    analysed_s = len(bb) / audio.rate
    say(0.0)
    offset, full = dsp.front_end(bb)
    core = full[dsp.TRIM : -dsp.TRIM]
    chosen = None
    for rate, line in candidates:
        sps = dsp.F4 // nxdn.SYMBOL_RATE[rate]
        rx = nxdn.rx_taps(sps)
        try:
            matched_view = dsp.eye(core, None, taps=rx, sps=sps)
        except ValueError:
            continue
        levels, instants = dsp.slice_symbols(full, rx, matched_view[0]["slope"], sps)
        found = nxdn.inspect(nxdn.to_dibits(levels))
        if found is not None:
            chosen = (rate, line, sps, matched_view, levels, instants, found)
            break
    if chosen is None:
        return Skipped(NO_SYNC)
    rate, line, sps, matched_view, levels, instants, found = chosen
    say(0.5)
    slope = matched_view[0]["slope"]
    views = {"raw": dsp.eye(core, None, slope, sps=sps), "nxdn": matched_view}
    matched, _, symbols = matched_view
    reliable, reason = eye4.reliability(matched["eye_snr_db"])
    nominal_outer, nominal_inner = nxdn.NOMINAL_HZ[rate]
    baud = nxdn.SYMBOL_RATE[rate]
    measured = dsp.sym_rate(audio.core_freq[:n_cap], audio.rate)[0]
    if abs(measured - baud) > eye4.RATE_TOLERANCE_HZ:  # the strongest line is not the clock: no finer figure
        measured = float(baud)
    frames = found["frames"]
    lich = Counter((f["lich"]["rf"], f["lich"]["outbound"]) for f in frames).most_common(1)[0][0]
    values: dict = {
        "nxdn_rate": rate,
        "symbol_rate_hz": _clean(measured, 2),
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
        "nxdn_frames": len(frames),
        "nxdn_frames_expected": found["slots"],
        "nxdn_frame_share": _clean(len(frames) / found["slots"], 3),
        "nxdn_ran": found["ran"],
        "nxdn_rans_seen": found["rans_seen"],
        "nxdn_rf_channel": lich[0],
        "nxdn_direction": "outbound" if lich[1] else "inbound",
        "nxdn_sacch_ok": sum(1 for f in frames if f["sacch"] and f["sacch"]["ok"]),
        "nxdn_facch1_ok": sum(1 for f in frames for m in f["facch1"] if m["ok"]),
        "nxdn_messages": dict(sorted(found["messages"].items())),
    }
    notes: list[str] = [VIEW_NOTE.format(outer=nominal_outer, inner=nominal_inner)]
    if capped:
        notes.append(f"Only the first {eye4.MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append(eye4.GAP_NOTE)
    if reason:
        notes.append(reason)
    else:
        values["outer_vs_nominal_pct"] = _clean((matched["outer_hz"] / nominal_outer - 1) * 100, 1)
        values["inner_vs_nominal_pct"] = _clean((matched["inner_hz"] / nominal_inner - 1) * 100, 1)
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
    if values["nxdn_frame_share"] < 0.8:
        notes.append(f"BER covers {counted} of {found['slots']} frames; the true rate is higher.")
    elif bits < 2000:
        notes.append(f"BER covers only {bits} bits, so the rate is coarse.")
    say(0.7)
    voice = voice_frames(found, instants)
    if voice is not None and rate != 48:
        notes.append(NXDN96_NOTE)
    elif voice is not None:
        values["nxdn_voice_frames"] = voice["frames"]
        if frames_dir is not None and n:
            write_frames(voice, n, frames_dir)
            # A call read as ciphered is held back; one whose cipher was not read (only a TX_REL) is handed over.
            if values.get("nxdn_cipher") not in (None, "none"):
                notes.append(ENCRYPTED_NOTE.format(cipher=values["nxdn_cipher"]))
                if decoder:
                    values.update(voice_decoded=False, voice_reason=ENCRYPTED_REASON)
            elif decoder:
                voice_values, voice_notes = voice_hook.decode(
                    "nxdn", decoder, frames_dir / f"{n}.frames", n, voice_dir, capped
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
                "counts": dsp.eye_density(g, info["instants"], radius, sps),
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
