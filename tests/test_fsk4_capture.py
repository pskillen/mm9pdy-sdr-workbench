"""The fsk4 analyser on two real M17 captures (and the two existing real fixtures, which must get no fsk4 result)."""

from pathlib import Path

import pytest

from tests.fsk4_helpers import analyse_to, rev_dir, whole

IQ = Path(__file__).parent / "fixtures" / "iq"


def _measure(tmp_path_factory, name, *, analyser="m17"):
    folder = analyse_to(tmp_path_factory.mktemp(name), IQ / f"{name}.u8", name=name)
    results, skipped = whole(folder, analyser=analyser)
    return folder, results, skipped


@pytest.fixture(scope="module")
def clipped(tmp_path_factory):
    return _measure(tmp_path_factory, "m17-154528")


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    return _measure(tmp_path_factory, "m17-155000")


def _db_at(result, hz):
    series = next(s for s in result["series"] if s["name"] == "response")
    nearest = min(range(len(series["x"])), key=lambda i: abs(series["x"][i] - hz))
    return series["y"][nearest]


def _rows(result):
    return {row[0]: dict(zip(result["table"]["columns"], row, strict=True)) for row in result["table"]["rows"]}


def test_m17_154528_the_clipped_voice_capture(clipped):
    _, results, skipped = clipped
    assert list(results) == ["1"] and skipped == {}
    result = results["1"]
    v = result["values"]
    rows = _rows(result)
    assert v["mode"] == "4fsk"
    assert v["outer_hz"] == pytest.approx(2105, rel=0.02) and v["inner_hz"] == pytest.approx(532, rel=0.02)
    assert v["ratio"] == pytest.approx(0.252, abs=0.01)
    assert v["eye_open"] == pytest.approx(0.31, abs=0.04) and v["eye_snr_db"] == pytest.approx(7.2, abs=1)
    assert rows["raw"]["outer_hz"] == pytest.approx(2263, rel=0.02) and rows["raw"]["inner_hz"] == pytest.approx(
        583, rel=0.02
    )
    assert v["eye_open_raw"] == pytest.approx(0.15, abs=0.04) and v["eye_open_rrc02"] == pytest.approx(0.28, abs=0.04)
    assert rows["rrc0.2"]["outer_hz"] == pytest.approx(2139, rel=0.02)
    assert v["symbol_rate_hz"] == pytest.approx(4800, abs=1)
    assert (v["m17_src"], v["m17_dst"], v["m17_lsf_crc_ok"]) == ("MM9PDY", "@ALL", True)
    assert v["m17_frames"] == pytest.approx(77, abs=3)
    assert v["ber_est"] == pytest.approx(0.0041, abs=0.002) and v["ber_bits"] == pytest.approx(20_864, abs=500)
    assert _db_at(result, 3000) == pytest.approx(-19.4, abs=3)
    assert _db_at(result, 300) == pytest.approx(0, abs=1) and _db_at(result, 2400) == pytest.approx(0, abs=1)
    # the transmitter and clipping read short of nominal: that is the measurement
    assert v["outer_vs_nominal_pct"] < -10


def test_m17_154528_pinned_values(clipped):
    v = clipped[1]["1"]["values"]
    assert v["outer_hz"] == pytest.approx(2104.6, abs=2) and v["ratio"] == pytest.approx(0.2529, abs=0.002)
    assert v["m17_frames"] == 77 and v["ber_est"] == pytest.approx(0.00412, abs=0.0005)


def test_m17_155000_the_clean_capture_with_a_wider_raw_eye(clean):
    _, results, skipped = clean
    assert list(results) == ["1"] and skipped == {}
    result = results["1"]
    v = result["values"]
    rows = _rows(result)
    assert v["mode"] == "4fsk"
    assert v["outer_hz"] == pytest.approx(2065, rel=0.02) and v["inner_hz"] == pytest.approx(731, rel=0.02)
    assert v["ratio"] == pytest.approx(0.354, abs=0.01)
    assert v["eye_open"] == pytest.approx(0.38, abs=0.04) and v["eye_snr_db"] == pytest.approx(8.8, abs=1)
    assert rows["raw"]["outer_hz"] == pytest.approx(2378, rel=0.02) and rows["raw"]["inner_hz"] == pytest.approx(
        790, rel=0.02
    )
    assert v["eye_open_raw"] == pytest.approx(0.55, abs=0.04) and v["eye_open_raw"] > v["eye_open"]
    assert v["eye_open_rrc02"] == pytest.approx(0.40, abs=0.04)
    assert (v["m17_src"], v["m17_dst"], v["m17_lsf_crc_ok"]) == ("MM9PDY", "ECHO", True)
    assert v["m17_frames"] == pytest.approx(79, abs=3)
    assert v["ber_est"] <= 0.0005


def test_the_two_existing_real_fixtures_get_no_fsk4_result(tmp_path_factory):
    for name in ("uv5r-131941", "gd77-132456"):
        folder = analyse_to(tmp_path_factory.mktemp(name), IQ / f"{name}.u8", name=name)
        results, skipped = whole(folder)
        assert results == {} and skipped, name
        assert not (rev_dir(folder) / "fsk4").exists() or not list((rev_dir(folder) / "fsk4").iterdir())
