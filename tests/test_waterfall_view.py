"""The waterfall explorer's view of a run: computed on request from `iq.u8`, never stored."""

import base64
import json
import time

import numpy as np
import pytest

from tests.fsk4_helpers import build_run
from tests.test_runs_api import authorize, make_client
from workbench.analysis import derived_gate as gate
from workbench.analysis import waterfall_view as wf
from workbench.sdk import synthetic

RATE = 240_000
OFFSET = 60_000
MANIFEST = {"frequencies": [{"hz": 433_400_000, "bandwidth_hz": 12_500}]}


def _run(root, iq, name="run", gaps=None):
    folder = build_run(root, iq, name=name, sample_rate=RATE, offset_hz=OFFSET, manifest=MANIFEST)
    record = json.loads((folder / "run.json").read_text())
    record["frequency_hz"] = 433_400_000
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    if gaps is not None:
        (folder / "rec.json").write_text(json.dumps({"gaps": gaps}), encoding="utf-8")
    return folder, record


def _tone(t, rel_hz, amp, phase=None):
    """A complex tone `rel_hz` from the channel (the channel sits at raw +OFFSET)."""
    ph = 2 * np.pi * (OFFSET + rel_hz) * t if phase is None else phase
    return amp * np.exp(1j * ph)


def _levels(body):
    raw = np.frombuffer(base64.b64decode(body["levels"]), np.uint8).reshape(body["rows"], body["cols"])
    return -raw.astype(np.float64) / 2  # dBFS


def _col(body, hz):
    return int((hz - body["f0"]) // body["col_hz"])


def _hz(body, col):
    return body["f0"] + (col + 0.5) * body["col_hz"]


@pytest.fixture(scope="module")
def sweep(tmp_path_factory):
    """8 s: a carrier keyed 1-5 s, a fixed tone at +25 kHz throughout, a pair at carrier +- s(t), s sweeping 22 to 14 kHz."""
    n = 8 * RATE
    t = np.arange(n) / RATE
    keyed = (t >= 1) & (t < 5)
    s = 22_000 - (t - 1) / 4 * 8_000
    pair = np.where(keyed, 1.0, 0.0)
    x = _tone(t, 0, 100) * keyed + _tone(t, 25_000, 3)
    for sign in (1, -1):
        phase = 2 * np.pi * np.cumsum(OFFSET + sign * s) / RATE
        x = x + pair * 3 * np.exp(1j * phase)
    x = x + np.random.default_rng(1).normal(0, 1, n) + 1j * np.random.default_rng(2).normal(0, 1, n)
    folder, record = _run(tmp_path_factory.mktemp("wf"), synthetic.to_u8(x))
    return folder, record


def test_the_auto_fft_follows_the_span_and_the_columns():
    assert wf.auto_nfft(RATE, -180_000, 60_000, 1024) == 1024
    assert wf.auto_nfft(RATE, -35_000, 35_000, 1024) == 4096
    assert wf.auto_nfft(RATE, -8_000, 8_000, 1024) == 16384
    assert wf.auto_nfft(RATE, 0, 10, 1024) == 65536
    assert wf.auto_nfft(RATE, -100_000, 100_000, 16) == 256


def test_the_fixed_line_lands_in_its_column_at_three_zooms(sweep):
    folder, record = sweep
    for f0, f1, nfft in ((None, None, 1024), (-35_000, 35_000, 4096), (20_000, 30_000, 32768)):
        body = wf.for_run(folder, record, t0=5.5, t1=8, f0=f0, f1=f1, rows=20)
        assert body["nfft"] == nfft
        mean = _levels(body).mean(axis=0)
        assert abs(_hz(body, int(np.argmax(mean))) - 25_000) <= body["col_hz"] + body["bin_hz"]
    # The span is the full capture round the channel, and every column is a plain number of Hz.
    assert body["span"] == [-RATE / 2 - OFFSET, RATE / 2 - OFFSET]
    assert body["channel_hz"] == 433_400_000 and body["bandwidth_hz"] == 12_500


def test_the_pair_sweeps_inward_between_early_and_late_rows(sweep):
    folder, record = sweep
    found = []
    for t0 in (1.3, 4.3):
        body = wf.for_run(folder, record, t0=t0, t1=t0 + 0.4, f0=5_000, f1=23_500, rows=4, nfft=8192)
        found.append(_hz(body, int(np.argmax(_levels(body).mean(axis=0)))))
    assert found[0] == pytest.approx(21_000, abs=600)
    assert found[1] == pytest.approx(15_000, abs=600)


def test_the_carrier_is_found_only_while_keyed(sweep):
    folder, record = sweep
    body = wf.for_run(folder, record, rows=80)
    assert body["carrier_dbfs"][5] is None and body["carrier_hz"][5] is None
    assert body["carrier_dbfs"][70] is None
    assert body["carrier_dbfs"][30] == pytest.approx(20 * np.log10(100 / 127.5), abs=1.0)
    assert abs(body["carrier_hz"][30]) <= body["bin_hz"]


def test_a_minus_50_dbc_tone_reads_minus_50_dbc(tmp_path):
    t = np.arange(4 * RATE) / RATE
    x = _tone(t, 0, 100) + _tone(t, 9_375, 100 * 10 ** (-50 / 20))
    x = x + np.random.default_rng(3).normal(0, 0.4, len(t)) + 1j * np.random.default_rng(4).normal(0, 0.4, len(t))
    folder, record = _run(tmp_path, synthetic.to_u8(x))
    body = wf.for_run(folder, record, f0=9_000, f1=9_750, rows=20, nfft=16384)
    levels = _levels(body)
    spur = levels[:, _col(body, 9_375)].mean()
    carrier = np.mean([c for c in body["carrier_dbfs"] if c is not None])
    assert spur - carrier == pytest.approx(-50, abs=0.5)


def test_a_one_bin_tone_keeps_its_level_when_many_bins_share_a_column(tmp_path):
    t = np.arange(2 * RATE) / RATE
    x = _tone(t, 9_375, 20) + np.random.default_rng(5).normal(0, 0.4, len(t)) + 0j
    folder, record = _run(tmp_path, synthetic.to_u8(x))
    expected = 20 * np.log10(20 / 127.5)
    for nfft in (4096, 16384):
        body = wf.for_run(folder, record, rows=8, cols=1024, nfft=nfft)
        assert body["col_hz"] > body["bin_hz"] or nfft == 4096
        level = _levels(body)[:, _col(body, 9_375)].mean()
        assert level == pytest.approx(expected, abs=0.6)


def test_a_recorder_gap_is_an_instant_and_a_row_inside_a_short_segment_is_a_gap_row(tmp_path):
    n = 8 * RATE
    t = np.arange(n) / RATE
    # Two gaps 500 samples apart leave a 500-sample segment at 3 s.
    gaps = [
        {"at_s": (720_000 + 100_000) / RATE, "missing_samples": 100_000},
        {"at_s": (720_500 + 150_000) / RATE, "missing_samples": 50_000},
    ]
    folder, record = _run(tmp_path, synthetic.to_u8(_tone(t, 5_000, 50)), gaps=gaps)
    whole = wf.for_run(folder, record, rows=40)
    assert [cut["t"] for cut in whole["cuts"]] == [3.0, 720_500 / RATE]
    assert whole["cuts"][0]["missing_s"] == pytest.approx(100_000 / RATE)
    assert whole["gap_rows"] == []
    body = wf.for_run(folder, record, t0=720_000 / RATE, t1=720_500 / RATE, rows=1, nfft=1024)
    assert body["gap_rows"] == [0]
    assert body["carrier_dbfs"] == [None]
    assert "1 row falls at a recorder gap." in body["notes"]
    assert (_levels(body) == -127.5).all()


def test_frames_per_row_and_the_sample_budget_are_bounded_and_say_so(sweep, monkeypatch):
    folder, record = sweep
    body = wf.for_run(folder, record, rows=10, nfft=1024)
    assert body["frames_per_row"] == 16
    monkeypatch.setattr(wf, "BUDGET_SAMPLES", 2**18)
    body = wf.for_run(folder, record, rows=600, nfft=1024)
    assert body["rows"] == 256 and body["frames_per_row"] == 1
    assert "Rows were capped at 256 to bound the work." in body["notes"]
    assert body["rows"] * body["frames_per_row"] * body["nfft"] <= 2**18
    assert any(note.startswith("Sampled") for note in body["notes"])


def test_rows_limited_by_the_fft_length_are_not_said_to_be_capped(sweep):
    folder, record = sweep
    body = wf.for_run(folder, record, t0=1, t1=1.05, rows=600, nfft=4096)
    assert body["rows"] < 600
    assert f"Rows limited to {body['rows']}: a row is never finer than a quarter of the FFT length." in body["notes"]
    assert not any("capped" in note for note in body["notes"])


def test_notes_say_when_time_or_frequency_resolution_is_limited(sweep):
    folder, record = sweep
    body = wf.for_run(folder, record, t0=1, t1=1.05, f0=0, f1=10, rows=40, nfft=4096)
    assert "Time resolution is limited by the FFT length (17 ms)." in body["notes"]
    assert "Zoomed past the bin width (58.6 Hz)." in body["notes"]


def test_peak_rows_are_never_below_average_rows(sweep):
    folder, record = sweep
    peak = _levels(wf.for_run(folder, record, t0=1, t1=3, rows=4, row="max"))
    mean = _levels(wf.for_run(folder, record, t0=1, t1=3, rows=4, row="mean"))
    assert (peak >= mean).all() and (peak > mean).any()


def test_a_recording_run_is_never_cached_and_a_finished_one_is(sweep, monkeypatch):
    folder, record = sweep
    monkeypatch.setattr(wf, "_CACHE", type(wf._CACHE)())
    wf.for_run(folder, record, rows=8, exact=False)
    assert not wf._CACHE
    first = wf.for_run(folder, record, rows=8)
    assert wf.for_run(folder, record, rows=8) is first and len(wf._CACHE) == 1


def test_a_request_that_waited_for_the_gate_is_answered_from_the_cache(sweep, monkeypatch):
    folder, record = sweep
    monkeypatch.setattr(wf, "_CACHE", type(wf._CACHE)())
    filled = {"by": "another request"}
    answers = iter([None, filled])  # empty before the gate, filled by the request it waited behind
    monkeypatch.setattr(wf, "_cached", lambda key: next(answers))
    assert wf.for_run(folder, record, t0=1, t1=3, rows=4) is filled


def test_nothing_is_written_to_the_run(tmp_path):
    t = np.arange(RATE) / RATE
    folder, record = _run(tmp_path, synthetic.to_u8(_tone(t, 0, 50)))
    before = sorted((p.name, p.stat().st_size) for p in folder.rglob("*"))
    wf.for_run(folder, record, rows=8)
    assert sorted((p.name, p.stat().st_size) for p in folder.rglob("*")) == before


def test_bad_requests_are_refused_in_plain_words(sweep, tmp_path):
    folder, record = sweep
    for kwargs in ({"t0": 9, "t1": 10}, {"t0": 3, "t1": 3}, {"f0": 5e6, "f1": 6e6}, {"nfft": "3000"}, {"nfft": 128}):
        with pytest.raises(wf.WaterfallError) as error:
            wf.for_run(folder, record, **kwargs)
        assert error.value.status == 400
    empty, empty_record = _run(tmp_path, np.zeros(0, np.uint8), name="empty")
    with pytest.raises(wf.WaterfallError) as error:
        wf.for_run(empty, empty_record)
    assert error.value.status == 409 and error.value.args[0] == "This run has no samples yet."
    with pytest.raises(wf.WaterfallError) as error:
        wf.for_run(folder, {"dongle": {}})
    assert error.value.status == 409 and "Could not read" in error.value.args[0]


def test_route(tmp_path):
    t = np.arange(2 * RATE) / RATE
    iq = synthetic.to_u8(_tone(t, 0, 80))
    with make_client(tmp_path) as client:
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {"frequency_hz": 433_400_000})
        iq.tofile(ref.dir / "iq.u8")
        store.update(ref, state="stopped", dongle={"sample_rate": RATE, "offset_hz": OFFSET})
        base = f"/api/runs/{ref.project}/{ref.id}/waterfall"
        assert client.get(base).status_code == 401
        authorize(client)
        response = client.get(base + "?rows=10&cols=64")
        assert response.status_code == 200
        assert "immutable" in response.headers["cache-control"]
        body = response.json()
        assert body["rows"] == 10 and body["cols"] == 64 and body["nfft"] == 256
        assert abs(_hz(body, int(np.argmax(_levels(body).mean(axis=0))))) <= 2 * body["col_hz"]
        assert client.get(f"/api/runs/{ref.project}/nope/waterfall").status_code == 404
        assert client.get(base + "?t0=5&t1=6").status_code == 400
        assert client.get(base + "?nfft=1000").status_code == 400
        assert client.get(base + "?rows=0").status_code == 422
        assert "iq.u8" in {p.name for p in ref.dir.iterdir()}
        # With another view holding the gate the answer is a 503 in plain words.
        monkey = pytest.MonkeyPatch()
        monkey.setattr(gate, "GATE_TIMEOUT_S", 0.2)
        assert gate._GATE.acquire(timeout=1)
        try:
            busy = client.get(base + "?rows=11")
            assert busy.status_code == 503 and "try again" in busy.json()["error"].lower()
            assert client.get(base + "?rows=10&cols=64").status_code == 200  # cached: no gate needed
        finally:
            gate._GATE.release()
            monkey.undo()


@pytest.mark.slow
def test_an_hour_long_overview_stays_inside_the_budget(tmp_path):
    folder = build_run(tmp_path, np.zeros(0, np.uint8), sample_rate=RATE, offset_hz=OFFSET, manifest=MANIFEST)
    with (folder / "iq.u8").open("r+b") as handle:
        handle.truncate(RATE * 3600 * 2)  # sparse
    record = json.loads((folder / "run.json").read_text())
    started = time.perf_counter()
    body = wf.for_run(folder, record, rows=1000, cols=1024)
    took = time.perf_counter() - started
    assert body["rows"] == 1000 and body["cols"] == 1024
    assert body["rows"] * body["frames_per_row"] * body["nfft"] <= wf.BUDGET_SAMPLES
    assert took < 3, f"overview took {took:.1f} s"
