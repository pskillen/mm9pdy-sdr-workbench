import pytest

from workbench.recorder.counters import BUFFER_BYTES, Counters


def test_counts_samples_and_clipped_bytes():
    counts = Counters(4)
    counts.on_buffer(bytes([0, 128, 255, 127, 0, 255, 1, 254]), 10)
    counts.on_buffer(bytes([0, 128, 127, 255]), 11)
    snapshot = counts.snapshot()
    assert snapshot["samples"] == 6
    assert snapshot["clip_samples"] == 6
    assert snapshot["clip_frac_1s"] == 0.5
    assert snapshot["expected_samples"] == 8
    assert snapshot["gaps"] == []

    counts.on_buffer(bytes([128, 128]), 12)
    assert counts.snapshot()["clip_frac_1s"] == 0


def test_checks_for_missing_samples_at_second_boundaries():
    counts = Counters(60_000)
    buffer = bytes([127]) * BUFFER_BYTES
    counts.on_buffer(buffer, 0)
    counts.on_buffer(buffer, 0.9)
    assert counts.snapshot()["gaps"] == []
    counts.on_buffer(buffer, 1.1)
    assert counts.snapshot()["gaps"] == [{"at_s": 1.1, "missing_samples": 33232}]

    for now in (1.34, 1.61, 1.89, 2.16):
        counts.on_buffer(buffer, now)
    assert len(counts.snapshot()["gaps"]) == 1


def test_one_buffer_of_jitter_is_tolerated():
    counts = Counters(BUFFER_BYTES)
    counts.on_buffer(bytes(BUFFER_BYTES), 0)
    counts.on_buffer(bytes(BUFFER_BYTES), 1)
    assert not counts.snapshot()["gaps"]


@pytest.mark.parametrize("rate", [262_144, 240_000])
@pytest.mark.parametrize("dropped", [1, 2])
@pytest.mark.parametrize("first_missing", [1, 20])
def test_dropped_buffers(rate, dropped, first_missing):
    counts = Counters(rate)
    buffer = bytes([127]) * BUFFER_BYTES
    samples = len(buffer) // 2
    for index in range(48):
        if not first_missing <= index < first_missing + dropped:
            counts.on_buffer(buffer, 10 + index * samples / rate)

    snapshot = counts.snapshot()
    assert snapshot["expected_samples"] == 48 * samples
    assert snapshot["samples"] == (48 - dropped) * samples
    assert [gap["missing_samples"] for gap in snapshot["gaps"]] == ([2 * samples] if dropped == 2 else [])
