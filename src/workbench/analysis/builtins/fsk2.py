"""Key-up-scope built-in: generic 2-FSK decode driven by a decode profile. See fsk2.md."""

from __future__ import annotations

from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import fsk
from workbench.profiles import Profile

NAME = "fsk2"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

MAX_ANALYSED_S = 20.0  # a data burst is short; the tone and sync search does not need more
SUMMARY = "Decodes a 2-FSK data burst with the project's decode profiles and reports sync, CRC and the fields."
OPTIONS = ()  # what it decodes comes from the project's `decode_profiles`, not from options
VALUES = {
    "looks_like_fsk": value(None, "True when the key-up has two steady tones and looks like a square 2-FSK wave."),
    "sync_found": value(None, "True when the profile's sync word was found."),
    "crc_ok": value(None, "True when a frame's CRC checked out."),
    "crc": value(None, "Which CRC variant matched; -le when its two bytes were little-endian."),
    "bit_rate": value("bit/s", "Measured bit rate."),
    "bit_rate_nominal": value("bit/s", "The profile's nominal bit rate nearest the measured one."),
    "tone_low_hz": value("Hz", "Frequency of the lower tone, relative to the carrier."),
    "tone_high_hz": value("Hz", "Frequency of the upper tone, relative to the carrier."),
    "tone_separation_hz": value("Hz", "Gap between the two tones."),
    "occupancy": value("fraction", "Share of samples sitting on one of the two tones (under 0.65 is not square FSK)."),
    "bit_order": value(None, "Bit order that decoded (msb or lsb first)."),
    "polarity": value(None, "Polarity that decoded: whether the upper tone is a 1 or a 0."),
    "length": value("bytes", "Frame length found."),
    "payload_hex": value(None, "The decoded payload as hex."),
    "text": value(None, "The payload as text, with control bytes shown."),
    "text_stripped": value(None, "The payload as text with the unprintable bytes removed."),
    "reason": value(None, "Why nothing decoded, in plain words (too short, no sync, ...)."),
    "profile": value(None, "The decode profile that gave the best result, as name@version."),
    "profile_status": value(None, "Whether that profile is verified or still inferred."),
    "fields": value(None, "The profile's fields read from the frame, by name; test them as fsk2.fields.<name>."),
}
UNITS = units(VALUES)
VALUE_KEYS = (
    "looks_like_fsk",
    "sync_found",
    "crc_ok",
    "crc",
    "bit_rate",
    "tone_low_hz",
    "tone_high_hz",
    "tone_separation_hz",
    "occupancy",
    "bit_order",
    "polarity",
    "length",
    "payload_hex",
    "text",
    "text_stripped",
    "reason",
)


def _score(info: dict) -> tuple[int, int, int]:
    return (int(bool(info.get("crc_ok"))), int(bool(info.get("sync_found"))), int(bool(info.get("looks_like_fsk"))))


def _nominal(profile: Profile, rate) -> int | None:
    return None if rate is None else min(profile.bit_rates, key=lambda nominal: abs(nominal - rate))


def run(audio: KeyAudio, profiles: list[Profile]) -> dict:
    """Try every profile on the key-up and report the best (CRC ok, then sync found, then FSK-looking)."""
    freq = audio.core_freq[: int(MAX_ANALYSED_S * audio.rate)]
    best: tuple[tuple, Profile, dict] | None = None
    for profile in profiles:
        info = fsk.inspect(freq, audio.rate, profile)  # fewer than 256 samples reports "too short"
        score = _score(info)
        if best is None or score > best[0]:
            best = (score, profile, info)
    assert best is not None, "fsk2 needs at least one decode profile"
    _, profile, info = best
    values = {key: info.get(key) for key in VALUE_KEYS}
    values["crc_ok"] = bool(info.get("crc_ok"))
    values.update(
        bit_rate_nominal=_nominal(profile, info.get("bit_rate")),
        profile=profile.ref,
        profile_status=profile.status,
        fields=info.get("fields") or {},
    )
    notes = []
    if info.get("inferred"):
        notes.append("inferred")
    notes.extend(info.get("field_notes") or [])
    if audio.truncated_s is not None or len(audio.core_freq) > len(freq):
        notes.append(f"Only the first {MAX_ANALYSED_S:.0f} s of the key-up was searched.")
    return make_result(NAME, VERSION, SHA256, SCOPE, values=values, units=UNITS, notes=notes)
