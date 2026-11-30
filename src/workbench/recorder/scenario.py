"""A test source's timeline: a JSON scenario rendered to unsigned IQ bytes, and capture playback checks.

Format: see docs/reference/test-scenario.md. Segments run in order, then the scene loops.
"""

import json
from io import BytesIO
from pathlib import Path

import numpy as np

from workbench.sdk import synthetic

AMP = 45.0  # counts of a "0 dB" carrier or tone, as in the demo scene
SIGMA = 1.2  # counts of the noise floor


class ScenarioError(RuntimeError):
    """A scenario file that cannot be used; the message is shown to the user."""


def capture_rate(iq: Path) -> int | None:
    """The sample rate a capture's neighbouring meta.json declares, or None when there is no meta.json."""
    meta = iq.with_name("meta.json")
    if not meta.is_file():
        return None
    try:
        rate = json.loads(meta.read_text(encoding="utf-8"))["sample_rate"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ScenarioError(f"Could not read the sample rate from {meta}") from None
    return int(rate)


def check_capture_rate(iq: Path, rate: int) -> None:
    declared = capture_rate(iq)
    if declared is not None and declared != rate:
        raise ScenarioError(f"{iq.name} was recorded at {declared} Hz; run the workbench at that sample rate")


def _number(segment: dict, key: str, default: float | None = None) -> float:
    value = segment.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ScenarioError(f"Scenario segment {segment.get('type')!r} needs a number for {key!r}")
    return float(value)


def _scaled(data: np.ndarray, db: float) -> np.ndarray:
    if not db:
        return data
    centred = data.astype(np.float32) - 127.5
    return np.clip(centred * 10 ** (db / 20) + 127.5, 0, 255).astype(np.uint8)


def _capture(segment: dict, base: Path, rate: int) -> np.ndarray:
    name = segment.get("path")
    if not isinstance(name, str) or not name:
        raise ScenarioError("Scenario segment 'capture' needs a 'path' to an iq.u8 file")
    iq = (base / name).resolve()
    if not iq.is_file():
        raise ScenarioError(f"Scenario capture not found: {iq}")
    check_capture_rate(iq, rate)
    data = np.fromfile(iq, np.uint8)
    data = data[: len(data) // 2 * 2]
    start = int(_number(segment, "start_s", 0) * rate) * 2
    seconds = segment.get("seconds")
    stop = len(data) if seconds is None else start + int(_number(segment, "seconds") * rate) * 2
    data = data[start:stop]
    if not len(data):
        raise ScenarioError(f"Scenario capture {iq.name} has no samples in the chosen range")
    return _scaled(data, _number(segment, "level_db", 0))


def _segment(index: int, segment: object, base: Path, rate: int, rf_hz: float) -> np.ndarray:
    if not isinstance(segment, dict):
        raise ScenarioError(f"Scenario segment {index + 1} must be an object")
    kind = segment.get("type")
    if kind == "capture":
        return _capture(segment, base, rate)
    seconds = _number(segment, "seconds")
    if seconds <= 0:
        raise ScenarioError(f"Scenario segment {index + 1} needs 'seconds' above zero")
    seed = int(_number(segment, "seed", index + 1))
    if kind == "noise":
        return synthetic.noise(seconds, fs=rate, sigma=_number(segment, "sigma", SIGMA), seed=seed)
    if kind not in ("carrier", "fm"):
        raise ScenarioError(
            f"Scenario segment {index + 1} has unknown type {kind!r}: use noise, carrier, fm or capture"
        )
    amp = AMP * 10 ** (_number(segment, "level_db", 0) / 20)
    fm = kind == "fm"
    return synthetic.tone_burst(
        seconds,
        0.0,
        offset_hz=_number(segment, "offset_hz", 0),
        deviation_hz=_number(segment, "deviation_hz", 2_500) if fm else 0.0,
        tone_hz=_number(segment, "tone_hz", 1_000) if fm else 0.0,
        amp=amp,
        sigma=_number(segment, "sigma", SIGMA),
        fs=rate,
        rf_hz=rf_hz,
        seed=seed,
    )


def render(spec: object, rate: int, rf_hz: float, base: Path) -> bytes:
    """The whole scenario as uint8 I,Q bytes. `base` is where relative capture paths start."""
    segments = spec.get("segments") if isinstance(spec, dict) else None
    if not isinstance(segments, list) or not segments:
        raise ScenarioError("The scenario needs a non-empty 'segments' list")
    return b"".join(_segment(i, s, base, rate, rf_hz).tobytes() for i, s in enumerate(segments))


def load(path: Path, rate: int, rf_hz: float) -> BytesIO:
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise ScenarioError(f"Could not read the scenario file {path}") from None
    except ValueError as exc:
        raise ScenarioError(f"The scenario file is not valid JSON: {exc}") from None
    return BytesIO(render(spec, rate, rf_hz, path.resolve().parent))
