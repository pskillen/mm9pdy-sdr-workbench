"""Key-up-scope built-in: generic 2-FSK decode driven by a decode profile. See fsk2.md."""

from __future__ import annotations

import numpy as np

from workbench.analysis.builtins.fsk4 import reliability
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import eye2, fsk
from workbench.profiles import Profile

NAME = "fsk2"
VERSION = "1.2.0"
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
    "decode_bit_rate": value("bit/s", "Clock trial used to read the frame, independent of the measured bit rate."),
    "bit_rate_nominal": value("bit/s", "The profile's nominal bit rate nearest the measured one."),
    "tone_low_hz": value("Hz", "Frequency of the lower tone, relative to the carrier."),
    "tone_high_hz": value("Hz", "Frequency of the upper tone, relative to the carrier."),
    "tone_separation_hz": value("Hz", "Gap between the two tones."),
    "occupancy": value("fraction", "Share of samples sitting on one of the two tones (under 0.65 is not square FSK)."),
    "eye_snr_db": value(
        "dB", "Half the gap between the tones over the RMS error of the symbols, from the decoder's view of the eye."
    ),
    "eye_open": value("fraction", "Eye opening of the decoder's view: 1 is fully open, 0 or below is closed."),
    "level_low_hz": value(
        "Hz", "The lower tone as fitted to the symbols of the decoder's view (the mean of the low cluster)."
    ),
    "level_high_hz": value(
        "Hz", "The upper tone as fitted to the symbols of the decoder's view (the mean of the high cluster)."
    ),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "Why the symbol decisions are not trusted, in plain words; empty when they are."),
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
# Read straight from the decoder's result; the rest of VALUES is set in `run` from the profile.
_EYE_KEYS = ("eye_snr_db", "eye_open", "level_low_hz", "level_high_hz", "decisions_reliable", "decisions_reason")
_SET_IN_RUN = ("bit_rate_nominal", "profile", "profile_status", "fields", *_EYE_KEYS)
VALUE_KEYS = tuple(key for key in VALUES if key not in _SET_IN_RUN)


def _score(info: dict) -> tuple[int, int, int]:
    return (int(bool(info.get("crc_ok"))), int(bool(info.get("sync_found"))), int(bool(info.get("looks_like_fsk"))))


def _nominal(profile: Profile, rate) -> int | None:
    return None if rate is None else min(profile.bit_rates, key=lambda nominal: abs(nominal - rate))


EYE_VIEWS = ("raw", "decoder")  # the discriminator as it is, then the 5-point median filter the decoder slices on
LEVELS_CONSEQUENCE = "The fitted tone levels are worked out from those decisions, so they are not measurements."


def _eye(freq: np.ndarray, rate: int, info: dict) -> dict | None:
    """The two-level eye at the measured bit rate, or None when no clock was found or the burst is too short."""
    bit_rate = info.get("bit_rate")
    if not bit_rate:
        return None
    return eye2.eyes({"raw": freq, "decoder": fsk.decoder_view(freq)}, rate / bit_rate)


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
    eye = _eye(freq, audio.rate, info)
    density, series = None, None
    if eye is not None:
        reliable, reason = reliability(eye["eye_snr_raw"], LEVELS_CONSEQUENCE)
        matched = eye["figures"][eye["matched"]]
        values.update({key: matched[key] for key in ("eye_snr_db", "eye_open", "level_low_hz", "level_high_hz")})
        values.update(decisions_reliable=reliable, decisions_reason=reason)
        density, series = eye["density"], [eye["histogram"]]
    notes = []
    if info.get("inferred"):
        notes.append("inferred")
    notes.extend(info.get("field_notes") or [])
    if audio.truncated_s is not None or len(audio.core_freq) > len(freq):
        notes.append(f"Only the first {MAX_ANALYSED_S:.0f} s of the key-up was searched.")
    return make_result(
        NAME, VERSION, SHA256, SCOPE, values=values, units=UNITS, series=series, density=density, notes=notes
    )
