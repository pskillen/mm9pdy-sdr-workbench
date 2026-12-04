"""Detector evidence for independently analysing transmissions within a key-up."""

import json

import numpy as np
import pytest

from tests.fsk4_helpers import FS, build_run, load
from workbench.analysis import keyup_audio, stream, worker
from workbench.analysis.builtins.fsk4 import Fsk4Analyser, Skipped
from workbench.sdk import synthetic

OFFSET = 50_000


def _tone(seconds, *, amp=45, offset=0, seed=1):
    return synthetic.tone_burst(seconds, 0, offset, 2_000, 1_000, amp=amp, sigma=2, seed=seed)


def _noise(seconds):
    return synthetic.noise(seconds, sigma=2)


@pytest.mark.parametrize("source", ["capture", "snr"])
def test_targeted_and_full_pass_find_the_same_transmissions(tmp_path, monkeypatch, source):
    # The power case starts beyond the first streaming chunk. The SNR case has too little quiet for a power floor.
    prefix, first, gap, second = (4.25, 0.72, 0.407, 0.73) if source == "capture" else (0, 0.32, 0.087, 0.43)
    iq = np.concatenate([_noise(prefix), _tone(first), _noise(gap), _tone(second, amp=25, offset=-300, seed=2)])
    manifest = {
        "analysers": {
            "detector": {"options": {"hang_s": 0.75}},
            "p25": {"options": {"max_analysed_s": 1.405}},
        }
    }
    folder = build_run(tmp_path, iq, manifest=manifest)
    seen = []

    def inspect(audio, *, max_analysed_s, **_options):
        n_cap = int(max_analysed_s * audio.rate)
        seen.append((audio.hot_windows.tolist(), audio.transmission_candidates(n_cap)))
        return Skipped("Test capture")

    monkeypatch.setattr(worker.p25, "run", inspect)
    worker.analyse_run(folder, 1, only="p25", threshold_db=12)

    assert load(folder, "detector.json")["values"]["floor_from"] == source
    assert len(load(folder, "summary.json")["keyups"]) == 1
    assert len(seen) == 1
    candidates = seen[0][1]
    assert len(candidates) == 2
    assert [candidate.evidence for candidate in candidates] == ["snr" if source == "snr" else "power"] * 2
    assert [candidate.t0_s for candidate in candidates] == pytest.approx([prefix, prefix + first + gap], abs=0.02)
    assert candidates[0].context_stop <= candidates[1].context_start
    if source == "snr":
        assert candidates[0].context_stop == candidates[1].context_start
        geometry = json.loads((folder / "run.json").read_text())["analysis"]["revs"][-1]["geometry"]
        assert geometry["floor_from"] == "snr"
        assert geometry["quiet_base_db"] < stream.QUIET_BASE_MAX_DB

    def unexpected_detection(*_args, **_options):
        pytest.fail("A targeted edit reran the outer detector.")

    monkeypatch.setattr(worker, "detect", unexpected_detection)
    worker.analyse_keyup(folder, 2, base_rev=1, number=1, analyser="p25")
    assert seen[1] == seen[0]

    # An older revision can lack both the exact floor and the floor provenance in its geometry.
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    record["analysis"]["revs"][-1].pop("geometry")
    record_path.write_text(json.dumps(record))
    worker.analyse_keyup(folder, 3, base_rev=2, number=1, analyser=None)
    assert seen[2] == seen[0]


def test_candidates_respect_caps_and_recorder_gaps(tmp_path):
    iq = np.concatenate([_noise(0.2), _tone(1.08), _noise(0.2), _tone(0.8), _noise(0.2)])
    path = tmp_path / "iq.u8"
    iq.tofile(path)
    cut = 1.753
    gaps = [{"at_s": cut + 0.1, "missing_samples": FS // 10}]
    det = stream.detect(path, FS, OFFSET, gaps=gaps, whole_capture=True)
    assert len(det.keyups) == 2
    before, after = [keyup_audio.load(det, keyup, path) for keyup in det.keyups]
    n_cap = int(1.105 * before.rate)

    both = before.transmission_candidates(len(before.core_freq))
    assert len(both) == 2
    assert both[0].context_stop <= both[1].context_start
    assert both[0].context_t0_s < both[0].t0_s < both[0].t1_s < both[0].context_t1_s
    [left] = before.transmission_candidates(n_cap)
    assert left.start == both[0].start
    assert left.stop == left.context_stop == n_cap + 1
    bb, duration, capped = Fsk4Analyser.capped_baseband(before, n_cap, candidate=left)
    np.testing.assert_array_equal(bb, before.bb[before.a0 + left.context_start : before.a0 + left.context_stop])
    assert duration == pytest.approx(left.t1_s - before.t0)
    assert capped

    [right] = after.transmission_candidates(n_cap)
    assert both[-1].context_t1_s <= cut <= right.context_t0_s == right.t0_s
    assert right.context_t1_s <= after.t0 + after.a1 / after.rate

    for keyup, audio in zip(det.keyups, (before, after), strict=True):
        targeted = stream.keyup_detection(
            path,
            FS,
            OFFSET,
            gaps,
            keyup,
            det.floor,
            det.threshold_db,
            measure_levels=False,
            candidate_windows=(n_cap + 1) // stream.WINDOW_AUDIO,
            floor_from=det.floor_from,
            quiet_base_db=det.quiet_base_db,
        )
        assert keyup_audio.load(targeted, keyup, path).transmission_candidates(n_cap) == audio.transmission_candidates(
            n_cap
        )
