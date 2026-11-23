import struct
import time
from unittest.mock import Mock

import pytest

from workbench.live import LiveTail, pack_wf
from workbench.live_detect import KeyupDetector
from workbench.sdk import synthetic

_FRAME = struct.Struct("<BIfhh140s")


def test_waterfall_frame_round_trip():
    row = bytes(range(140))
    frame = pack_wf(73, 1.25, 12.34, -6.78, row)
    assert len(frame) == 153
    assert _FRAME.unpack(frame) == (1, 73, 1.25, 1234, -678, row)


@pytest.mark.parametrize("rate", [240_000, 1_024_000, 3_200_000])
def test_growing_capture_publishes_waterfall_and_keyup(tmp_path, rate):
    path = tmp_path / "iq.u8"
    hub = Mock()
    marks = [{"t": 0.1, "label": "Earlier"}, {"t": 0.15, "label": "Nearest"}, {"t": 0.3, "label": "During"}]
    tail = LiveTail(path, rate, 50_000, hub, KeyupDetector(), lambda: marks)
    data = synthetic.dead_carrier(0.25, 0.2, fs=rate, offset_hz=18).tobytes()
    chunk = rate // 5 * 2

    tail.start()
    try:
        with path.open("wb", buffering=0) as output:
            output.write(data[:chunk])
            deadline = time.monotonic() + 5
            while hub.publish_binary.call_count == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert hub.publish_binary.call_count > 0
            for start in range(chunk, len(data), chunk):
                output.write(data[start : start + chunk])
    finally:
        tail.stop()

    frames = [_FRAME.unpack(call.args[0]) for call in hub.publish_binary.call_args_list]
    assert [frame[1] for frame in frames] == list(range(1, 33))
    assert [frame[2] for frame in frames] == pytest.approx([n / 50 for n in range(1, 33)])
    assert all(len(frame[-1]) == 140 for frame in frames)

    on, off, keyup = [call.args for call in hub.publish.call_args_list]
    assert on == ("onair", {"on": True, "t": pytest.approx(0.2, abs=0.08)})
    assert off == ("onair", {"on": False, "t": pytest.approx(0.45, abs=0.08)})
    assert keyup[0] == "keyup"
    assert keyup[1] == {
        "live_id": 1,
        "t0": on[1]["t"],
        "t1": off[1]["t"],
        "tags": {},
        "step": None,
        "marker": "Nearest",
    }
    assert tail.keyups() == [keyup[1]]
    state = hub.publish_state.call_args.args
    assert state[0] == "live"
    assert state[1]["keyups"] == 1
    assert state[1]["f0"] == pytest.approx(-25_000, abs=800)
    assert state[1]["f1"] == pytest.approx(25_000, abs=800)
    assert state[1]["peak_snr_db"] > state[1]["snr_db"]
    assert -80 < state[1]["level_dbfs"] < 0  # the channel's level against full scale, from the same window


def test_stop_with_final_size_skips_most_of_a_long_backlog(tmp_path):
    rate = 240_000
    path = tmp_path / "iq.u8"
    path.write_bytes(synthetic.noise(10, fs=rate, sigma=1.2).tobytes())
    hub = Mock()
    tail = LiveTail(path, rate, 50_000, hub, KeyupDetector(), list)
    tail.start()
    tail.stop(path.stat().st_size)
    # At most 2 s of catch-up (100 hops) plus whatever ran before the stop arrived.
    assert hub.publish_binary.call_count < 250


def test_stop_before_start_is_safe(tmp_path):
    LiveTail(tmp_path / "iq.u8", 240_000, 50_000, Mock(), KeyupDetector(), list).stop(0)
