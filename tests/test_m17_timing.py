"""M17 errors are counted at the eye's timing, and no frame is lost for it.

A sync word is found at several sample phases. The decoder once kept, per frame, the phase with the fewest corrected
bits and reported those, which was the best-looking decode of every frame and under-read the BER. It still keeps the
frame from the phase that decodes best (so a weak frame any phase can read is kept, with its IDs and voice), but the
errors it reports are counted at the phase with the most open eye, against that frame encoded again."""

import gzip
import json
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


def samples(name):
    plain = IQ / f"{name}.u8"
    return np.frombuffer(
        plain.read_bytes() if plain.exists() else gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8
    )


def heard(tmp_path, name, offset=50_000.0, snr_db=None, seed=100, threshold_db=10.0):
    """The 48 kHz discriminator of each key-up of a capture, as the m17 analyser hands it to the decoder. With
    `snr_db`, white noise is added to the IQ first (SNR in 12.5 kHz against the signal's 90th percentile level)."""
    iq = samples(name)
    if snr_db is not None:
        rate = json.loads((IQ / f"{name}.json").read_text())["sample_rate"]
        data = iq.astype(float) - 127.5
        z = data[::2] + 1j * data[1::2]
        sigma = np.percentile(abs(z), 90) * np.sqrt(rate / 12500 / 2) * 10 ** (-snr_db / 20)
        rng = np.random.default_rng(seed)
        z = z + sigma * (rng.normal(size=len(z)) + 1j * rng.normal(size=len(z)))
        z *= min(1, 90 / np.percentile(abs(z), 99.9))
        out = np.empty(2 * len(z))
        out[::2], out[1::2] = z.real, z.imag
        iq = np.clip(np.round(out + 127.5), 0, 255).astype(np.uint8)
    raw = tmp_path / f"{name}.u8"
    raw.write_bytes(iq.tobytes())
    det = detect(raw, 240_000, offset, threshold_db=threshold_db)
    found = []
    for keyup in det.keyups:
        audio = keyup_audio.load(det, keyup, raw)
        _, full = dsp.front_end(audio.bb[audio.a0 : audio.a1])
        found.append(signal.resample_poly(full, 1, 4).astype(np.float32))
    return found


def as_main_did(monkeypatch, audio):
    """The frames the decoder kept before m17 1.2.0: every sample phase a candidate of its own, the best decode kept
    and its corrected bits reported."""
    every = [(score, frame) for score, frame, *_ in m17._sync_candidates(audio, RATE)]
    with monkeypatch.context() as patch:
        patch.setattr(m17, "_frame_candidates", lambda audio, rate: every)
        return m17.inspect(audio, RATE)["frames"]


def errors(frames):
    return sum(frame["bit_errors"] for frame in frames if "bit_errors" in frame)


def identity(frames):
    return [(frame["kind"], frame.get("number"), frame.get("payload_hex"), frame["time_s"]) for frame in frames]


def test_the_encoder_is_the_inverse_of_the_viterbi_decoder():
    rng = np.random.default_rng(1)
    for pattern, length in ((m17.P1, 240), (m17.P2, 144), (m17.P3, 206)):
        data = rng.integers(0, 2, length)
        sent = m17.encode(data, pattern)
        assert len(sent) == (368 if pattern is not m17.P2 else 272)
        received = sent.copy()
        received[rng.choice(len(sent), 5, replace=False)] ^= 1
        decoded, metric = m17.viterbi(received, pattern, (length + 7) // 8, length)
        assert (np.unpackbits(np.frombuffer(decoded, np.uint8))[:length] == data).all() and metric == 5
        assert m17.coded_errors(received, pattern, data) == 5


def on_air(number, payload, flips):
    """A stream frame's 48 bytes as received with `flips` of its 272 coded bits wrong."""
    data = np.unpackbits(np.frombuffer(number.to_bytes(2, "big") + payload, np.uint8))
    coded = np.concatenate([np.zeros(96, np.uint8), m17.encode(data, m17.P2)])
    coded[96 + np.arange(flips) * (272 // max(flips, 1))] ^= 1  # spread out, so the decoder still finds the frame
    idx = np.arange(368)
    sent = np.empty(368, np.uint8)
    sent[(45 * idx + 92 * idx * idx) % 368] = coded
    whitened = bytes(a ^ b for a, b in zip(np.packbits(sent).tobytes(), m17.RANDOM))
    return m17.SYNC["stream"].to_bytes(2, "big") + whitened


def phase(at, eye, number, payload, flips, score=0.99):
    """One sample phase of a stream frame's sync word as `_sync_candidates` gives it, `flips` coded bits wrong."""
    frame = on_air(number, payload, flips)
    decoded = m17.decode_frame(frame)
    decoded.update(time_s=round(at / RATE, 4), sync_quality=round(score, 3), eye_error=eye)
    return (score, decoded, at, frame)


def test_the_frame_is_the_best_decode_and_its_errors_are_counted_at_the_eyes_timing(monkeypatch):
    one, two = bytes(range(16)), bytes(range(16, 32))
    found = [
        # Three sample phases of one stream frame. The middle one has the most open eye and 9 wrong bits there; the
        # first decodes with 3.
        phase(1000, 0.30, 4, one, 3),
        phase(1001, 0.20, 4, one, 9),
        phase(1002, 0.25, 4, one, 6),
        # The same kind of sync word five symbols later is another alignment, not another timing of that frame.
        phase(1050, 0.50, 9, two, 1),
        # Equal eyes: the better sync score is the eye's timing.
        (0.990, {"kind": "EOT", "time_s": 0.0625, "sync_quality": 0.99, "eye_error": 0.15}, 3000, b""),
        (0.995, {"kind": "EOT", "time_s": 0.0625, "sync_quality": 0.995, "eye_error": 0.15}, 3001, b""),
    ]
    assert [frame["bit_errors"] for _, frame, *_ in found[:4]] == [3, 9, 6, 1]  # each phase decodes the frame sent
    # At the eye's phase the frame has 17 bits wrong: more than a stream frame may have to be kept on its own.
    eye_phase = on_air(4, one, 17)
    found[1] = (*found[1][:3], eye_phase)
    assert m17.decode_frame(eye_phase)["bit_errors"] >= 15 or m17.decode_frame(eye_phase)["number"] != 4
    monkeypatch.setattr(m17, "_sync_candidates", lambda audio, rate: found)
    kept = [frame for _, frame in m17._frame_candidates([], RATE)]
    assert [
        (f["kind"], f.get("number"), f.get("bit_errors"), f.get("decode_errors"), f["eye_error"]) for f in kept
    ] == [
        ("stream", 4, 17, 3, 0.20),  # kept by the phase that decodes with 3, counted at the eye's
        ("stream", 9, 1, 1, 0.50),
        ("EOT", None, None, None, 0.15),
    ]
    assert kept[0]["time_s"] == round(1000 / RATE, 4)
    # The accept rule reads the decode's corrected bits, so the frame with 17 counted errors is not turned away.
    anchor = {"time_s": kept[0]["time_s"]}
    assert [f["number"] for _, f in m17._grid_frames([(1, kept[0])], anchor).values()] == [4]


def test_on_a_real_capture_the_same_frames_are_kept_and_the_ber_is_read_at_the_eyes_timing(tmp_path, monkeypatch):
    """Only the setup and 74 stream frames contribute to BER."""
    (audio,) = heard(tmp_path, "m17-154528")
    result = m17.inspect(audio, RATE)
    ber, bits, frames = dsp.ber_estimate(result["frames"])
    assert (errors(result["frames"]), bits, frames) == (53, 20496, 75) and ber == pytest.approx(53 / 20496)
    old = as_main_did(monkeypatch, audio)
    assert errors(old) == 44 and identity(old) == identity(result["frames"])
    false_sync = [frame for frame in result["frames"] if frame["kind"] == "packet"]
    assert not false_sync
    luckier = [f for f in result["frames"] if f.get("bit_errors", 0) > f.get("decode_errors", 0)]
    assert len(luckier) >= 3  # frames another phase decodes with fewer corrected bits than the eye's timing has


@pytest.mark.parametrize(("snr_db", "threshold_db"), [(15, 10.0), (16, 10.0), (12, 6.0)])
def test_with_noise_no_frame_is_lost_and_no_frame_reads_fewer_errors(tmp_path, monkeypatch, snr_db, threshold_db):
    """The same capture with noise added. Reading only the eye's phase (as this branch first did) dropped stream frames
    with 15 or more errors there that another phase decodes with 13 or 14, and the BER fell. Every frame the old
    decoder kept is kept, the same frame, and each reads at least as many errors."""
    total = old_total = kept = over = 0
    for audio in heard(tmp_path, "m17-154528", snr_db=snr_db, threshold_db=threshold_db):
        new = m17.inspect(audio, RATE)["frames"]
        old = as_main_did(monkeypatch, audio)
        assert identity(new) == identity(old)
        for a, b in zip(new, old, strict=True):
            assert a.get("bit_errors", 0) >= b.get("bit_errors", 0)
            assert a.get("decode_errors") == b.get("bit_errors")
        total, old_total, kept = total + errors(new), old_total + errors(old), kept + len(new)
        over += sum(f["kind"] == "stream" and f["bit_errors"] >= 15 for f in new)
    assert kept > 60 and total > old_total > 200
    assert over >= 1  # a kept stream frame with 15 or more errors at the eye's timing: counted, not dropped


def test_a_false_sync_word_in_the_payload_with_a_good_eye_does_not_displace_the_real_frame(tmp_path):
    """The owner's DM-32UV capture: a packet sync word turns up in one stream frame's payload, a few symbols off, with
    a marginally more open eye than the frame itself. It is another alignment, not a timing of that frame, so the
    decode still rejects it and no stream frame is lost."""
    (audio,) = heard(tmp_path, "dm32-fault-short", offset=60_000.0)
    result = m17.inspect(audio, RATE)
    stream = [frame for frame in result["frames"] if frame["kind"] == "stream"]
    numbers = [frame["number"] for frame in stream]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers))) and len(numbers) >= 20
    assert not any(frame["bit_errors"] for frame in stream)
    assert any(
        frame["kind"] == "packet" and frame["decode_errors"] > 15 for _, frame in m17._frame_candidates(audio, RATE)
    )


def test_stream_setup_leaves_a_false_packet_slot_missing_but_packet_setup_keeps_weak_packets():
    packet = {"kind": "packet", "time_s": 0.04, "bit_errors": 42, "sync_quality": 0.9}
    candidates = [(0.9, packet)]
    assert not m17._grid_frames(candidates, {"time_s": 0, "mode": "stream"})
    assert m17._grid_frames(candidates, {"time_s": 0, "mode": "packet"})[1][1] == packet
