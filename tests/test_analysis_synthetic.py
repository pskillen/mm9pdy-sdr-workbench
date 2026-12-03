import json
import os
import signal
import subprocess
import sys
import tracemalloc
from pathlib import Path

import numpy as np
import pytest

from workbench.analysis import revs
from workbench.analysis.result import make_result, validate
from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic


def _scene(fs):
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, fs=fs, seed=3)
    dead = synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, fs=fs, seed=4)
    return np.concatenate([voice, dead])


@pytest.mark.parametrize("fs", [240_000, 1_024_000])
def test_tone_and_dead_carrier_at_both_sample_rates(make_run, analyse, fs):
    folder = make_run(_scene(fs), sample_rate=fs, name=f"scene{fs}")
    summary, levels, detector = analyse(folder)
    assert [k["t0"] for k in summary["keyups"]] == pytest.approx([0.5, 2.5], abs=0.08)
    assert [k["length_s"] for k in summary["keyups"]] == pytest.approx([1.0, 1.0], abs=0.1)
    voice, dead = levels["1"]["values"], levels["2"]["values"]
    assert voice["peak_dev_hz"] == pytest.approx(2500, rel=0.05)
    assert voice["silent"] is False
    assert dead["peak_dev_hz"] < 200  # noise only: well under the 2500 Hz of the voice burst
    assert dead["silent"] is True
    assert dead["rms_dev_audio_hz"] < 10
    assert voice["offset_hz"] == pytest.approx(300, abs=30)
    assert voice["clip_frac"] == 0
    assert detector["values"]["keyups"] == 2


def test_ctcss_only_carrier_is_silent(make_run, analyse):
    iq = synthetic.tone_burst(1.5, 0.5, 0.0, 500.0, 100.0, amp=50, seed=9)
    summary, levels, _ = analyse(make_run(iq))
    values = levels["1"]["values"]
    assert len(summary["keyups"]) == 1
    assert values["peak_dev_hz"] > 400
    assert values["rms_dev_audio_hz"] < 10
    assert values["silent"] is True


def test_gap_splits_keyups_and_flags_after_gap(make_run, analyse):
    fs = 240_000
    first = synthetic.tone_burst(0.8, 0.3, 0.0, 2000.0, 1000.0, amp=50, seed=5)
    second = synthetic.tone_burst(0.8, 0.3, 0.0, 2000.0, 1000.0, amp=50, seed=6)
    iq = np.concatenate([first, second])
    cut_s = len(first) / 2 / fs
    gap = {"at_s": cut_s + 0.1, "missing_samples": 24_000}
    summary, _, _ = analyse(make_run(iq, gaps=[gap]))
    assert [k["after_gap"] for k in summary["keyups"]] == [False, True]
    for keyup in summary["keyups"]:
        assert not (keyup["t0"] < cut_s < keyup["t1"])


def test_no_keyup_spans_a_gap_in_the_middle_of_a_burst(make_run, analyse):
    iq = synthetic.tone_burst(1.0, 0.5, 0.0, 2000.0, 1000.0, amp=50, seed=7)
    cut_s = 1.0
    gap = {"at_s": cut_s + 0.05, "missing_samples": 12_000}
    summary, _, detector = analyse(make_run(iq, gaps=[gap]))
    assert len(summary["keyups"]) == 2
    for keyup in summary["keyups"]:
        assert not (keyup["t0"] < cut_s < keyup["t1"])
    assert summary["keyups"][1]["after_gap"] is True
    assert detector["values"]["gaps"] == 1


@pytest.mark.slow
def test_two_minutes_run_in_bounded_memory(tmp_path, make_run, capsys):
    folder = make_run(np.zeros(0, np.uint8), name="long")
    with open(folder / "iq.u8", "wb") as out:
        for index in range(6):
            synthetic.noise(10, sigma=1.0, seed=100 + index).tofile(out)
            synthetic.tone_burst(2.0, 4.0, 200.0, 2000.0, 1000.0, amp=50, seed=200 + index).tofile(out)
    assert (folder / "iq.u8").stat().st_size == 120 * 240_000 * 2
    tracemalloc.start()
    try:
        analyse_run(folder, 1)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    assert peak < 150 * 1024 * 1024, f"peak {peak / 1e6:.0f} MB"
    summary = json.loads((folder / "analysis/rev-1/summary.json").read_text())
    assert len(summary["keyups"]) == 6


def test_upto_bytes_analyses_only_that_much(make_run, analyse):
    fs = 240_000
    iq = _scene(fs)
    folder = make_run(iq)
    limit = int(2.0 * fs) * 2
    summary, _, detector = analyse(folder, upto_bytes=limit)
    assert summary["provisional"] is True
    assert summary["upto_bytes"] == limit
    assert detector["values"]["seconds"] == pytest.approx(2.0)
    assert [k["t0"] for k in summary["keyups"]] == pytest.approx([0.5], abs=0.08)
    assert all(k["t1"] <= 2.0 + 1e-6 for k in summary["keyups"])
    record = json.loads((folder / "run.json").read_text())
    assert record["analysis"]["current_rev"] == 1
    assert record["analysis"]["provisional"] is True


def test_revision_is_written_whole_or_not_at_all(make_run):
    folder = make_run(_scene(240_000))
    analyse_run(folder, 1, point=True)
    assert revs.current(folder) == 1

    class Boom:
        pass

    with pytest.raises(TypeError):
        revs.write_rev(folder, 2, {"summary.json": Boom()}, provisional=False, upto_bytes=None)
    assert not revs.rev_dir(folder, 2).exists()
    assert revs.current(folder) == 1
    assert not list((folder / "analysis").glob(".rev-*"))


def test_killed_worker_leaves_the_previous_revision_and_no_partial_dir(make_run):
    folder = make_run(_scene(240_000))
    analyse_run(folder, 1)
    command = [sys.executable, "-I", "-m", "workbench.analysis.worker", str(folder)]
    process = subprocess.Popen(
        [*command, "--rev", "2"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True
    )
    assert process.stdout.readline()
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    assert revs.current(folder) == 1
    assert not revs.rev_dir(folder, 2).exists()
    # Simulate a worker killed between creating the temp dir and the rename.
    stale = folder / "analysis" / ".rev-2.tmp"
    stale.mkdir()
    (stale / "summary.json").write_text("{")
    done = subprocess.run([*command, "--rev", "2"], check=False, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert not stale.exists()
    assert revs.current(folder) == 2
    assert json.loads(done.stdout.strip().splitlines()[-1])["phase"] == "done"


def test_revisions_keep_the_newest_two(make_run):
    folder = make_run(_scene(240_000))
    for rev in (1, 2, 3):
        analyse_run(folder, rev)
    assert sorted(p.name for p in (folder / "analysis").iterdir()) == ["rev-2", "rev-3"]
    assert revs.next_rev(folder) == 4


def test_an_analyser_failure_is_a_status_not_a_crash(make_run, monkeypatch):
    from workbench.analysis.builtins import levels

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(levels, "run", broken)
    folder = make_run(_scene(240_000))
    analyse_run(folder, 1)
    root = folder / "analysis/rev-1"
    results = json.loads((root / "levels.json").read_text())["keyups"]
    assert results["1"]["status"] == "error"
    assert "boom" in results["1"]["error"]
    assert json.loads((root / "detector.json").read_text())["status"] == "ok"
    assert json.loads((root / "summary.json").read_text())["errors"] == 2


def test_result_validator_rejects_bad_shapes():
    good = make_result("x", "1.0.0", "00", "keyup", values={"a": 1})
    validate(good)
    with pytest.raises(ValueError):
        validate({**good, "status": "meh"})
    with pytest.raises(ValueError):
        validate({**good, "series": [{"name": "s", "unit": "Hz", "t0": 0, "dt": 0, "y": [1]}]})
    with pytest.raises(ValueError):
        validate({**good, "verdict": "pass"})
    xy = {"name": "s", "unit": "dB", "x": [1, 2], "x_unit": "Hz", "y": [3, 4]}
    validate({**good, "series": [xy]})


@pytest.mark.skipif(not os.environ.get("WORKBENCH_PROFILING_CAPTURES"), reason="profiling captures not provided")
def test_profiling_capture_smoke(make_run, analyse):
    source = Path(os.environ["WORKBENCH_PROFILING_CAPTURES"]) / "d890_dmr.u8"
    ten_seconds = 10 * 1_024_000 * 2
    with open(source, "rb") as file:
        data = np.frombuffer(file.read(ten_seconds), np.uint8)
    summary, _, detector = analyse(make_run(data, sample_rate=1_024_000, offset_hz=60_000))
    assert detector["status"] == "ok"
    assert summary["errors"] == 0


@pytest.mark.slow
def test_a_long_keyup_at_1_024_msps_is_measured_whole_in_bounded_memory(make_run, capsys):
    fs = 1_024_000
    folder = make_run(np.zeros(0, np.uint8), sample_rate=fs, name="longkeyup")
    with open(folder / "iq.u8", "wb") as out:
        for index in range(4):
            synthetic.noise(2, fs=fs, sigma=1.0, seed=300 + index).tofile(out)
        for index in range(20):
            piece = synthetic.tone_burst(2.0, 0.0, 200.0, 2500.0, 1000.0, amp=50, fs=fs, seed=400 + index)
            piece.tofile(out)
        for index in range(4):
            synthetic.noise(2, fs=fs, sigma=1.0, seed=310 + index).tofile(out)
    tracemalloc.start()
    try:
        analyse_run(folder, 1)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    capsys.readouterr()
    assert peak < 150 * 1024 * 1024, f"peak {peak / 1e6:.0f} MB"
    root = folder / "analysis/rev-1"
    result = json.loads((root / "levels.json").read_text())["keyups"]["1"]
    values = result["values"]
    assert values["length_s"] == pytest.approx(40.0, abs=0.2)
    assert values["peak_dev_hz"] == pytest.approx(2500, rel=0.05)
    assert values["silent"] is False
    assert not any("first 60 s" in note for note in result["notes"])
    assert len(result["series"][1]["y"]) == pytest.approx(40 / 0.02, rel=0.02)


def test_keyup_ending_just_before_a_gap_is_flagged_near_gap(make_run, analyse):
    fs = 240_000
    # Key-up on 0.3-1.1 s; the gap is noticed at 1.4 s (file position), inside the one-second notice window.
    first = synthetic.tone_burst(0.8, 0.3, 0.0, 2000.0, 1000.0, amp=50, seed=15)
    second = synthetic.tone_burst(0.8, 3.0, 0.0, 2000.0, 1000.0, amp=50, seed=16)
    iq = np.concatenate([first, second])
    cut_s = len(first) / 2 / fs
    summary, _, detector = analyse(make_run(iq, gaps=[{"at_s": cut_s + 0.1, "missing_samples": 24_000}]))
    assert [k["near_gap"] for k in summary["keyups"]] == [True, False]
    assert detector["table"]["columns"][-1] == "near_gap"


def _write_longfast_capture(out, seconds):
    """A 1.024 MS/s capture with three packets separated by quiet intervals."""
    rate = 1_024_000
    cursor = 0
    for index, start in enumerate((3, 9, 15), 1):
        sample = start * rate
        synthetic.noise((sample - cursor) / rate, fs=rate, seed=index).tofile(out)
        payload = f"LongFast packet {index}".encode()
        frame = synthetic.lora_packet(payload, fs=rate, rf_hz=250_000, sf=11, bw=250_000, sync_word=0x2B, pad=0)
        frame.tofile(out)
        cursor = sample + len(frame) // 2
    remaining = seconds * rate - cursor
    while remaining:
        count = min(remaining, rate)
        synthetic.noise(count / rate, fs=rate, seed=remaining).tofile(out)
        remaining -= count


def test_three_lora_keyups_at_1_024_msps(make_run, analyse):
    rate = 1_024_000
    folder = make_run([], sample_rate=rate, offset_hz=250_000)
    with (folder / "iq.u8").open("wb") as out:
        _write_longfast_capture(out, 20)
    assert (folder / "iq.u8").stat().st_size == 2 * 20 * rate
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    record["project_snapshot"] = {"manifest": {"frequencies": [{"hz": 869525000, "bandwidth_hz": 250_000}]}}
    record_path.write_text(json.dumps(record))
    summary, _, _ = analyse(folder)
    assert [row["t0"] for row in summary["keyups"]] == pytest.approx([3, 9, 15], abs=0.03)
    root = folder / "analysis/rev-1"
    measured = json.loads((root / "lora.json").read_text())
    assert measured["skipped"] == {}
    assert list(measured["keyups"]) == ["1", "2", "3"]
    for n, result in measured["keyups"].items():
        values = result["values"]
        assert values["lora_crc_ok"] is True
        assert values["lora_sync_word"] == "0x2B"
        assert values["lora_payload_hex"] == f"LongFast packet {n}".encode().hex()
        assert result["series"] == []
        full = json.loads((root / result["series_file"]).read_text())
        assert full["series"][0]["name"] == "symbols"
        assert len(full["table"]["rows"]) == 1

    # Measure which other gated analysers claim these key-ups in Detect.
    claims = {}
    for name in ("fm", "fsk4", "am", "ssb", "dmr", "m17", "p25", "nxdn"):
        result = json.loads((root / f"{name}.json").read_text())
        assert all(row["status"] == "ok" for row in result["keyups"].values())
        claims[name] = list(result["keyups"])
    assert claims == {name: [] for name in claims}


@pytest.mark.parametrize("name", ["lora-meshcore-public", "lora-meshcore-scotland"])
def test_real_lora_fixture_through_worker(make_run, name):
    import gzip

    from tests.conftest import FIXTURES

    metadata = json.loads((FIXTURES / f"{name}.json").read_text())
    iq = np.frombuffer(gzip.decompress((FIXTURES / f"{name}.u8.gz").read_bytes()), np.uint8)
    folder = make_run(iq, sample_rate=metadata["sample_rate"], offset_hz=metadata["offset_hz"])
    # These weak captures need a lower threshold to reach the LoRa analyser.
    analyse_run(folder, 1, only="lora", threshold_db=6)
    root = folder / "analysis/rev-1"
    measured = json.loads((root / "lora.json").read_text())["keyups"]
    values = [result["values"] for result in measured.values() if result["values"].get("lora_sync_word") == "0x12"]
    assert len(values) == 1
    expected = {**metadata["expected"], "sync_word": f"0x{metadata['expected']['sync_word']:02X}"}
    assert {key: values[0][f"lora_{key}"] for key in expected} == expected


def test_lora_worker_and_sdk_follow_mode_intent(make_run, monkeypatch):
    from workbench.analysis import keyup_audio, keyup_iq

    iq = synthetic.tone_burst(0.8, 0.4, 300, 2500, 1000)
    folder = make_run(iq)
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    used_options = []
    load = keyup_iq.load

    def load_iq(*args, scan_options, **kwargs):
        used_options.append(scan_options)
        return load(*args, scan_options=scan_options, **kwargs)

    def unexpected_audio_load(*args, **kwargs):
        pytest.fail("a LoRa-only run should not use the audio stream")

    monkeypatch.setattr(keyup_iq, "load", load_iq)
    monkeypatch.setattr(keyup_audio, "load", unexpected_audio_load)
    analyse_run(folder, 1, only="lora")
    result = json.loads((folder / "analysis/rev-1/lora.json").read_text())
    assert result["keyups"]["1"]["values"]["sync"] is False
    assert used_options == [{"bws": (62_500, 125_000, 250_000), "sfs": (7, 8, 9, 10, 11, 12)}]
    opts = {"sf": 11, "bw_hz": 125_000}
    keyup, _ = synthetic.make_keyup(iq, needs=(), builtins=("lora",), builtin_options={"lora": opts})
    assert keyup.values["lora"]["sync"] is False
    assert used_options[-1] == {"sfs": (11,), "bws": (125_000,)}

    record["project_snapshot"] = {"manifest": {"analysers": {"lora": {"mode": "off"}}}}
    record_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="The lora analyser is off"):
        analyse_run(folder, 2, only="lora")
    keyup, _ = synthetic.make_keyup(iq, needs=(), builtins=("lora",), builtin_options={"lora": {"mode": "off"}})
    assert "lora" not in keyup.values
    assert len(used_options) == 2
