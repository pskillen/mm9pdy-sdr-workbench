"""Shared result construction for the two TEXT analysers."""

from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.declare import option, units, value
from workbench.analysis.result import make_result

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
}


def declarations(name, fields):
    return {
        "sync": value(None, "Whether a packet sync was found."),
        **{
            f"{name}_{field}": value(None, DESCRIPTIONS.get(field, f"TEXT {field.replace('_', ' ')}."))
            for field in fields
        },
    }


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
        table={"columns": columns, "rows": rows} if rows else None,
        notes=notes,
    )
