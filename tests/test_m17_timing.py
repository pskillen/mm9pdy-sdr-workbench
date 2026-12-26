"""M17 frame timing is set from the eye, never from the decode.

A sync word is found at several sample phases. The decoder once kept, per frame, the phase with the fewest corrected
bits, which reported the best-looking decode of every frame and under-read the BER. It now keeps the phase with the
most open eye, whatever each phase decodes to, and the decode only accepts or rejects the frame."""

import gzip
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from workbench.analysis import keyup_audio
from workbench.analysis.stream import detect
from workbench.dsp import fsk4 as dsp
from workbench.dsp import m17

IQ = Path(__file__).parent / "fixtures" / "iq"
RATE = dsp.IN_RATE
HALF_SYMBOL = RATE / 4800 / 2


def heard(tmp_path, name, offset=50_000.0):
    """The 48 kHz discriminator of a capture's first key-up, as the m17 analyser hands it to the decoder."""
    raw = tmp_path / f"{name}.u8"
    plain = IQ / f"{name}.u8"
    raw.write_bytes(plain.read_bytes() if plain.exists() else gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()))
    det = detect(raw, 240_000, offset, threshold_db=10.0)
    audio = keyup_audio.load(det, det.keyups[0], raw)
    _, full = dsp.front_end(audio.bb[audio.a0 : audio.a1])
    return signal.resample_poly(full, 1, 4).astype(np.float32)


def candidate(kind, at, eye, errors, score=0.99, **more):
    frame = {"kind": kind, "time_s": round(at / RATE, 4), "sync_quality": round(score, 3), "eye_error": eye}
    return (score, {**frame, "bit_errors": errors, **more}, at)


def test_one_timing_is_kept_per_sync_word_by_its_eye_whatever_each_phase_decodes_to(monkeypatch):
    found = [
        # Three sample phases of one stream frame: the middle one has the most open eye and the most corrected bits.
        candidate("stream", 1000, 0.30, 0, number=4),
        candidate("stream", 1001, 0.20, 7, number=4),
        candidate("stream", 1002, 0.25, 3, number=4),
        # The same kind of sync word five symbols later is another alignment, not another timing of that frame.
        candidate("stream", 1050, 0.50, 1, number=9),
        # A different sync word at the same place is kept as its own candidate too.
        candidate("packet", 1001, 0.10, 40),
        # Equal eyes: the better sync score decides.
        candidate("EOT", 3000, 0.15, 0, score=0.990),
        candidate("EOT", 3001, 0.15, 0, score=0.995),
    ]
    monkeypatch.setattr(m17, "_sync_candidates", lambda audio, rate: found)
    kept = [(frame["kind"], frame["eye_error"], frame["bit_errors"]) for _, frame in m17._frame_candidates([], RATE)]
    assert kept == [("stream", 0.20, 7), ("packet", 0.10, 40), ("stream", 0.50, 1), ("EOT", 0.15, 0)]
    assert [score for score, frame in m17._frame_candidates([], RATE) if frame["kind"] == "EOT"] == [0.995]


def test_on_a_real_capture_the_ber_is_read_at_the_eyes_timing_not_the_luckiest_phase(tmp_path, monkeypatch):
    """The owner's M17 capture with real bit errors. Choosing each frame's phase by its corrected bits reported 86
    errors; at the timing the eye gives there are 95, in the same 76 frames."""
    audio = heard(tmp_path, "m17-154528")
    every = m17._sync_candidates(audio, RATE)
    monkeypatch.setattr(m17, "_sync_candidates", lambda audio, rate: every)
    at = {id(frame): start for _, frame, start in every}
    kept = m17._frame_candidates(audio, RATE)
    luckier = 0
    for _, frame in kept:
        phases = [
            other
            for _, other, start in every
            if other["kind"] == frame["kind"] and abs(start - at[id(frame)]) <= HALF_SYMBOL / 2
        ]
        assert frame["eye_error"] == min(other["eye_error"] for other in phases)
        luckier += any(other.get("bit_errors", 0) < frame.get("bit_errors", 0) for other in phases)
    assert luckier >= 5  # frames where another phase decodes with fewer corrected bits, and is not chosen for it
    assert len(kept) < len(every) / 2  # several phases each
    result = m17.inspect(audio, RATE)
    ber, bits, frames = dsp.ber_estimate(result["frames"])
    errors = sum(frame["bit_errors"] for frame in result["frames"] if "bit_errors" in frame)
    assert (errors, bits, frames) == (95, 20864, 76) and ber == pytest.approx(95 / 20864)

    # The old rule on the same candidates, for the record of what it hid.
    monkeypatch.setattr(m17, "_frame_candidates", lambda audio, rate: [(score, frame) for score, frame, _ in every])
    old = m17.inspect(audio, RATE)["frames"]
    assert sum(frame["bit_errors"] for frame in old if "bit_errors" in frame) == 86 and len(old) == len(
        result["frames"]
    )


def test_a_false_sync_word_in_the_payload_with_a_good_eye_does_not_displace_the_real_frame(tmp_path):
    """The owner's DM-32UV capture: a packet sync word turns up in one stream frame's payload, a few symbols off, with
    a marginally more open eye than the frame itself. It is another alignment, not a timing of that frame, so the
    decode still rejects it and no stream frame is lost."""
    audio = heard(tmp_path, "dm32-fault-short", offset=60_000.0)
    result = m17.inspect(audio, RATE)
    stream = [frame for frame in result["frames"] if frame["kind"] == "stream"]
    numbers = [frame["number"] for frame in stream]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers))) and len(numbers) >= 20
    assert not any(frame["bit_errors"] for frame in stream)
    assert any(
        frame["kind"] not in ("stream", "LSF", "EOT") and "bit_errors" in frame and frame["bit_errors"] > 15
        for _, frame in m17._frame_candidates(audio, RATE)
    )
