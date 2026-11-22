"""What Radio B showed matches what the SDR decoded from the air."""

from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["fsk2"]
SCOPE = "keyup"


def check(keyup, run):
    typed_text, typed_seq, rx = keyup.input.get("text"), keyup.input.get("seq"), keyup.input.get("rx")
    if typed_text is None and typed_seq is None and rx is None:
        return verdict("unrated", "nothing was typed for this send")
    air = keyup.values["fsk2"]
    if not air.get("crc_ok"):
        return verdict("unrated", "no clean decode on air to compare with")
    if rx == "Drop":
        return verdict("warn", "Radio B dropped a send that decoded cleanly on air: a receive-side miss")
    if typed_text is not None and str(typed_text).strip() != str(air.get("text_stripped") or "").strip():
        return verdict("fail", f"Radio B showed {typed_text!r}, the air carried {air.get('text_stripped')!r}")
    seq = air.get("fields", {}).get("seq")
    if typed_seq is not None and seq is not None and int(typed_seq) != seq:
        return verdict("fail", f"Radio B showed seq {typed_seq}, the air carried seq {seq}")
    return verdict("pass", "what Radio B showed matches the air")
