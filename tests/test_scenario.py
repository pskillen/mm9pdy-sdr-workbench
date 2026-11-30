import json
import subprocess
import sys
import time

import numpy as np
import pytest

from workbench.recorder import scenario

RATE = 48_000


def _render(spec, base):
    return np.frombuffer(scenario.render(spec, RATE, 12_000, base), np.uint8)


def _power(data):
    return float(np.std(data.astype(np.float32) - 127.5))


def test_segments_render_to_the_right_length_and_level(tmp_path):
    spec = {
        "segments": [
            {"type": "noise", "seconds": 0.5},
            {"type": "fm", "seconds": 0.5},
            {"type": "carrier", "seconds": 0.5, "level_db": -20},
        ]
    }
    data = _render(spec, tmp_path)
    assert len(data) == int(1.5 * RATE) * 2
    half = RATE // 2 * 2
    noise, loud, quiet = data[:half], data[half : 2 * half], data[2 * half :]
    assert _power(loud) > 5 * _power(noise)
    assert _power(loud) > 3 * _power(quiet) > _power(noise)


def test_capture_segment_slices_scales_and_checks_rate(tmp_path):
    iq = tmp_path / "cap" / "iq.u8"
    iq.parent.mkdir()
    iq.write_bytes(bytes([227, 27] * RATE))  # one second at +100 / -100
    (iq.parent / "meta.json").write_text(json.dumps({"sample_rate": RATE}))
    spec = {"segments": [{"type": "capture", "path": "cap/iq.u8", "seconds": 0.5, "level_db": -6.0206}]}
    data = _render(spec, tmp_path)
    assert len(data) == RATE
    assert abs(float(data[0]) - 177.5) <= 1  # halved: 127.5 + 50
    with pytest.raises(scenario.ScenarioError, match="recorded at 48000 Hz"):
        scenario.render(spec, 240_000, 0, tmp_path)


@pytest.mark.parametrize(
    "spec",
    [
        [],
        {"segments": []},
        {"segments": [{"type": "x", "seconds": 1}]},
        {"segments": [{"type": "noise", "seconds": 0}]},
    ],
)
def test_bad_scenarios_say_what_is_wrong(spec, tmp_path):
    with pytest.raises(scenario.ScenarioError):
        scenario.render(spec, RATE, 0, tmp_path)


def test_recorder_plays_a_scenario_in_real_time_and_loops(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"segments": [{"type": "noise", "seconds": 0.4}, {"type": "fm", "seconds": 0.4}]}))
    iq = tmp_path / "iq.u8"
    command = [sys.executable, "-I", "-m", "workbench.recorder", "--source", "demo", "--freq", "433350000"]
    command += ["--rate", str(RATE), "--gain", "auto", "--ppm", "0", "--dagc", "off", "--max-samples", str(RATE * 2)]
    started = time.monotonic()
    subprocess.run([*command, "--demo-scenario", str(path), str(iq)], check=True, timeout=10)
    assert time.monotonic() - started >= 1.9  # paced at the sample rate
    data = np.fromfile(iq, np.uint8)
    assert len(data) == RATE * 4
    scene = int(0.8 * RATE) * 2
    assert np.array_equal(data[:scene], data[scene : 2 * scene])
    assert _power(data[: scene // 2]) < _power(data[scene // 2 : scene])
