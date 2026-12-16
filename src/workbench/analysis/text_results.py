"""Shared result construction for the two TEXT analysers."""

import numpy as np

from workbench.analysis.builtins.fsk4 import Skipped, reliability
from workbench.analysis.declare import option, units, value
from workbench.analysis.result import make_result
from workbench.dsp import eye2
from workbench.dsp.text import RATE

OPTIONS = (option("rates", "list", [450, 1200], "Baud rates to search, from 150 to 4800."),)
COMMON = (
    "ok",
    "check",
    "text",
    "packets",
    "packets_ok",
    "bit_rate",
    "deviation_hz",
    "centre_hz",
    "preamble_bits",
    "sync_errors",
    "margin",
    "raw_hex",
    "truncated",
)
EYE = ("eye_snr_db", "eye_open", "level_low_hz", "level_high_hz", "decisions_reliable", "decisions_reason")
EYE_UNITS = {"eye_snr_db": "dB", "eye_open": "fraction", "level_low_hz": "Hz", "level_high_hz": "Hz"}
EYE_VIEWS = ("raw", "decoder")  # the discriminator as it is, then the half-bit mean the decoder slices on
FIVE = (
    "format",
    "weak",
    "sender",
    "number",
    "part",
    "parts",
    "kind",
    "reply_to_sender",
    "reply_to_number",
    "message",
    "relay",
)
K5 = ("length", "crc", "seed")
DESCRIPTIONS = {
    "reply_to_sender": "Sender of the original message acknowledged by this reply.",
    "reply_to_number": "Number of the original message acknowledged by this reply.",
    "eye_snr_db": "Half the gap between the tones over the RMS error of the symbols, from the first packet's eye.",
    "eye_open": "Eye opening of the first packet, as the decoder sees it: 1 is fully open, 0 or below is closed.",
    "level_low_hz": "The lower tone as fitted to the symbols of the first packet (the mean of the low cluster).",
    "level_high_hz": "The upper tone as fitted to the symbols of the first packet (the mean of the high cluster).",
    "decisions_reliable": "False when the eye SNR is under 6 dB: the fitted levels are not measurements.",
    "decisions_reason": "Why the symbol decisions are not trusted, in plain words; empty when they are.",
}
LEVELS_CONSEQUENCE = "The fitted tone levels are worked out from those decisions, so they are not measurements."


def declarations(name, fields):
    return {
        "sync": value(None, "Whether a packet sync was found."),
        **{
            f"{name}_{field}": value(EYE_UNITS.get(field), DESCRIPTIONS.get(field, f"TEXT {field.replace('_', ' ')}."))
            for field in fields
        },
    }


def packet_eye(freq: np.ndarray, packet: dict) -> dict | None:
    """The two-level eye of one packet's span of the key-up: the raw discriminator, then the signal as the decoder
    slices it (the mean over each bit's middle half, which a half-bit boxcar centred on the bit gives)."""
    lo, hi = int(packet["t_start_s"] * RATE), int(packet["t_end_s"] * RATE)
    raw = np.asarray(freq[lo:hi], np.float64)
    step = RATE / packet["bit_rate"]
    width = max(1, round(step / 2))
    if len(raw) < 2 * width + 1:
        return None
    sliced = np.convolve(raw, np.ones(width) / width, mode="same")
    return eye2.eyes({"raw": raw, "decoder": sliced}, step)


def run(module, key, kind, expect):
    packets = [p for p in key.text_scan if p["kind"] == kind]
    if not packets and not expect:
        return Skipped(f"no {'5RM or AES TEXT' if kind == '5rm' else 'K5'} sync")
    prefix = module.NAME + "_"
    values = {
        "sync": bool(packets),
        prefix + "packets": len(packets),
        prefix + "packets_ok": sum(p["result"].get("ok") is True for p in packets),
    }
    notes = []
    rows = []
    density, series = None, None
    columns = ["t_s", "airtime_ms", "ok", "check", "text", "weak"]
    if packets:
        first = packets[0]
        for field in COMMON + (FIVE if kind == "5rm" else K5):
            if field in ("packets", "packets_ok", "message"):
                continue
            if field in ("reply_to_sender", "reply_to_number"):
                val = (first["result"].get("reply_to") or {}).get(field.removeprefix("reply_to_"))
            else:
                val = first["result"].get(field, first.get(field))
            if val is not None or field == "ok" and field in first["result"]:
                values[prefix + field] = val
        if kind == "5rm":
            first_result = first["result"]
            parts = {
                r["part"]: r["text"]
                for packet in packets
                if (r := packet["result"]).get("ok") is True
                and r.get("kind") == "message"
                and r.get("sender") == first_result.get("sender")
                and r.get("number") == first_result.get("number")
                and r.get("parts") == first_result.get("parts")
            }
            if parts:
                values[prefix + "message"] = "".join(parts[index] for index in sorted(parts))
        freq = getattr(key, "core_freq", None)  # a stub key without audio has no eye
        eye = None if freq is None else packet_eye(freq, first)
        if eye is not None:
            reliable, reason = reliability(eye["eye_snr_raw"], LEVELS_CONSEQUENCE)
            matched = eye["figures"][eye["matched"]]
            values.update({prefix + name: matched[name] for name in EYE[:4]})
            values.update({prefix + "decisions_reliable": reliable, prefix + "decisions_reason": reason})
            density, series = eye["density"], [eye["histogram"]]
        for p in packets:
            result = p["result"]
            rows.append(
                [
                    key.t0 + key.a0 / key.rate + p["t_start_s"],
                    (p["t_end_s"] - p["t_start_s"]) * 1000,
                    result.get("ok"),
                    result.get("check"),
                    result.get("text"),
                    p.get("weak"),
                ]
            )
            notes.extend(p.get("notes", []))
            if result.get("format") == "aes":
                notes.append("Encrypted (AES TEXT): the text cannot be read without the key.")
    if (key.a1 - key.a0) / key.rate > 20:
        notes.append("Only the first 20 s of this key-up were analysed.")
    return make_result(
        module.NAME,
        module.VERSION,
        module.SHA256,
        module.SCOPE,
        values=values,
        units=units(module.VALUES),
        series=series,
        density=density,
        table={"columns": columns, "rows": rows} if rows else None,
        notes=notes,
    )
