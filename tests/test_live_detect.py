from unittest.mock import Mock

import numpy as np
import pytest

from workbench.live import LiveTail
from workbench.live_detect import KeyupDetector
from workbench.sdk import synthetic

_RATE = 240_000
_OFFSET = 50_000


def _detect(tmp_path, raw):
    path = tmp_path / "iq.u8"
    path.write_bytes(raw.tobytes())
    hub = Mock()
    tail = LiveTail(path, _RATE, _OFFSET, hub, KeyupDetector(), list)
    tail.start()
    tail.stop()
    return [call.args for call in hub.publish.call_args_list]


def _burst(seconds_on, pad=0.2):
    return synthetic.tone_burst(seconds_on, pad, offset_hz=400, deviation_hz=2500, tone_hz=1000)


def test_tone_burst_has_one_keyup_on_the_capture_clock(tmp_path):
    events = _detect(tmp_path, _burst(0.4))
    assert [kind for kind, _ in events] == ["onair", "onair", "keyup"]
    assert events[-1][1]["t0"] == pytest.approx(0.2, abs=0.08)
    assert events[-1][1]["t1"] == pytest.approx(0.6, abs=0.08)


def test_bursts_with_40_ms_gap_join_into_one_keyup(tmp_path):
    middle = _burst(0.2, pad=0.02)
    quiet = synthetic.noise(0.18, fs=_RATE, sigma=1)
    events = _detect(tmp_path, np.concatenate([quiet, middle, middle, quiet]))
    assert [kind for kind, _ in events] == ["onair", "onair", "onair", "onair", "keyup"]
    assert events[-1][1]["t0"] == pytest.approx(0.2, abs=0.08)
    assert events[-1][1]["t1"] == pytest.approx(0.64, abs=0.08)


@pytest.mark.parametrize("shift_ms", [0, 8, 16, 18])
def test_30_ms_blip_is_dropped(tmp_path, shift_ms):
    prefix = synthetic.noise(shift_ms / 1000, fs=_RATE, sigma=1)
    raw = np.concatenate([prefix, _burst(0.03)])
    assert [kind for kind, _ in _detect(tmp_path, raw)] == ["onair", "onair"]


def test_hysteresis_and_join_boundary():
    detector = KeyupDetector()
    assert detector.feed(0, 10, -60) == [("on", 0)]
    assert detector.feed(0.03, 8, -60) == []
    assert detector.feed(0.05, 7, -60) == []
    assert detector.feed(0.06, 6.99, -60) == [("off", 0.06)]
    assert detector.feed(0.119, 2, -60) == []
    assert detector.feed(0.12, 10, -60) == [
        ("keyup", {"live_id": 1, "t0": 0, "t1": 0.06}),
        ("on", 0.12),
    ]


def test_finalize_closes_an_open_span_that_meets_the_minimum():
    detector = KeyupDetector()
    assert detector.feed(0, 10, -60) == [("on", 0)]
    assert detector.finalize(0.05) == [("off", 0.05), ("keyup", {"live_id": 1, "t0": 0, "t1": 0.05})]
    assert not detector.on_air


def test_finalize_drops_a_span_below_the_minimum():
    detector = KeyupDetector()
    detector.feed(0, 10, -60)
    assert detector.finalize(0.04) == [("off", 0.04)]
    assert detector.finalize(1) == []


def test_finalize_emits_a_release_still_inside_the_join_window():
    detector = KeyupDetector()
    detector.feed(0, 10, -60)
    assert detector.feed(0.06, 0, -60) == [("off", 0.06)]
    assert detector.feed(0.08, 0, -60) == []
    assert detector.finalize(0.08) == [("keyup", {"live_id": 1, "t0": 0, "t1": 0.06})]


def test_capture_ending_in_a_burst_still_gets_its_keyup(tmp_path):
    raw = np.concatenate([synthetic.noise(0.2, fs=_RATE, sigma=1.2), _burst(0.4, pad=0)])
    events = _detect(tmp_path, raw)
    assert [kind for kind, _ in events] == ["onair", "onair", "keyup"]
    assert events[-1][1]["t0"] == pytest.approx(0.2, abs=0.08)
    assert events[-1][1]["t1"] == pytest.approx(0.6, abs=0.08)


def test_a_key_up_is_open_while_on_air_and_until_it_is_published():
    detector = KeyupDetector()
    assert not detector.open
    detector.feed(0, 10, -60)
    assert detector.open and detector.on_air
    assert detector.feed(0.06, 0, -60) == [("off", 0.06)]
    assert detector.open and not detector.on_air  # it may still join the next burst, so it is not counted yet
    assert detector.feed(0.12, 0, -60)[0][0] == "keyup"
    assert not detector.open


def test_the_tail_is_not_keyed_once_it_has_stopped(tmp_path):
    path = tmp_path / "iq.u8"
    path.write_bytes(_burst(0.5, pad=0.0).tobytes())  # the capture ends on air
    tail = LiveTail(path, _RATE, _OFFSET, Mock(), KeyupDetector(), list)
    assert not tail.keyed()
    tail.start()
    tail.stop()
    assert not tail.keyed() and len(tail.keyups()) == 1


def test_the_tail_stays_keyed_until_a_closing_key_up_is_in_its_list(tmp_path):
    detector = KeyupDetector()
    tail = LiveTail(tmp_path / "iq.u8", _RATE, _OFFSET, Mock(), detector, list)
    tail._started = True
    tail._dispatch(detector.feed(0, 10, -60))
    tail._dispatch(detector.feed(0.06, 0, -60))
    assert tail.keyed() and not tail.keyups()
    events = detector.feed(0.12, 0, -60)  # the detector has closed it, but the key-up is not published yet
    assert not detector.open
    assert tail.keyed()
    tail._dispatch(events)
    assert not tail.keyed() and len(tail.keyups()) == 1
