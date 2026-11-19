from workbench.recorder.counters import BUFFER_BYTES, Counters


def test_counts_samples_and_clipped_bytes():
    counts = Counters(4)
    counts.on_buffer(bytes([0, 128, 255, 127, 0, 255, 1, 254]), 10)
    counts.on_buffer(bytes([0, 128, 127, 255]), 11)
    snapshot = counts.snapshot()
    assert snapshot["samples"] == 6
    assert snapshot["clip_samples"] == 6
    assert snapshot["clip_frac_1s"] == 0.5
    assert snapshot["expected_samples"] == 4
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
    assert counts.snapshot()["gaps"] == [{"at_s": 1.1, "missing_samples": 16848}]

    for now in (1.34, 1.61, 1.89, 2.16):
        counts.on_buffer(buffer, now)
    assert len(counts.snapshot()["gaps"]) == 1


def test_one_buffer_of_jitter_is_tolerated():
    counts = Counters(BUFFER_BYTES)
    counts.on_buffer(bytes(BUFFER_BYTES), 0)
    counts.on_buffer(bytes(BUFFER_BYTES), 1.5)
    assert not counts.snapshot()["gaps"]
