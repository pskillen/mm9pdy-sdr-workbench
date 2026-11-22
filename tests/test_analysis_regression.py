"""Regression tests on trimmed real captures (see tests/fixtures/iq/make_fixtures.py).

The pinned values are what the streaming analysis measured when it was written; the prototype's own numbers are
asserted within their stated tolerances.
"""

import json

import pytest

from tests.conftest import FIXTURES

pytestmark = pytest.mark.skipif(not (FIXTURES / "uv5r-131941.u8").exists(), reason="fixtures missing")


def _fixture(make_run, name):
    meta = json.loads((FIXTURES / f"{name}.json").read_text())
    folder = make_run(FIXTURES / f"{name}.u8", sample_rate=meta["sample_rate"], offset_hz=meta["offset_hz"], name=name)
    return folder, meta


@pytest.fixture
def uv5r(make_run, analyse):
    folder, meta = _fixture(make_run, "uv5r-131941")
    summary, levels, detector = analyse(folder)
    return summary, levels, detector, meta


@pytest.fixture
def gd77(make_run, analyse):
    folder, meta = _fixture(make_run, "gd77-132456")
    summary, levels, detector = analyse(folder)
    return summary, levels, detector, meta


def test_uv5r_two_keyups_match_the_prototype(uv5r):
    summary, levels, _, meta = uv5r
    assert [round(k["t0"], 2) for k in summary["keyups"]] == pytest.approx([1.24, 8.96], abs=0.08)
    for found, proto in zip(summary["keyups"], meta["prototype_keyups"], strict=True):
        assert found["length_s"] == pytest.approx(proto["length"], abs=0.1)
        assert found["values"]["peak_dev_hz"] == pytest.approx(proto["peak_dev_hz"], rel=0.05)
        assert found["values"]["offset_hz"] == pytest.approx(proto["offset_hz"], abs=25)
        assert found["values"]["clip_frac"] == 0
    for number in ("1", "2"):
        v = levels[number]["values"]
        assert v["offset_hz"] == pytest.approx(v["offset_demod_hz"], abs=25)
        assert levels[number]["verdict"] is None


def test_uv5r_dead_carrier_is_silent_and_voice_is_not(uv5r):
    _, levels, _, _ = uv5r
    voice, dead = levels["1"]["values"], levels["2"]["values"]
    assert dead["silent"] is True
    assert voice["silent"] is False
    assert dead["rms_dev_audio_hz"] < 10 < voice["rms_dev_audio_hz"]
    # Pinned to the values measured with the 200 ms trim and the 300 Hz - 3 kHz band.
    assert voice["rms_dev_audio_hz"] == pytest.approx(31.7, rel=0.15)
    assert dead["rms_dev_audio_hz"] == pytest.approx(2.0, rel=0.15)


def test_gd77_reference_voice(gd77, uv5r):
    _, levels, detector, _ = gd77
    summary = gd77[0]
    assert len(summary["keyups"]) == 1
    keyup = summary["keyups"][0]
    assert keyup["t0"] == pytest.approx(1.25, abs=0.08)
    v = levels["1"]["values"]
    assert v["peak_dev_hz"] == pytest.approx(648, rel=0.05)
    assert v["offset_hz"] == pytest.approx(-320, abs=25)
    assert v["silent"] is False
    assert v["clip_frac"] > 0.01
    assert any("clipped" in note for note in levels["1"]["notes"])
    assert v["rms_dev_audio_hz"] == pytest.approx(70.2, rel=0.15)
    # Dead < 10 < 20 < quiet voice < GD77.
    uv5r_levels = uv5r[1]
    assert uv5r_levels["2"]["values"]["rms_dev_audio_hz"] < 10
    assert 20 < uv5r_levels["1"]["values"]["rms_dev_audio_hz"] < v["rms_dev_audio_hz"]
    assert detector["values"]["keyups"] == 1
    assert detector["scope"] == "capture"


def test_fixture_clip_is_zero_for_the_uv5r_capture(uv5r):
    assert all(k["values"]["clip_frac"] == 0 for k in uv5r[0]["keyups"])
