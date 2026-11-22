import json
import time
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import FIXTURES
from workbench.analysis.worker import analyse_run
from workbench.dsp import core, fsk
from workbench.profiles import parse_profile, resolve_profile
from workbench.sdk import synthetic

RATE = 48_000.0


def _square(bitrate, length, seq, sync=fsk.SYNC):
    bits = fsk.bytes_to_bits(fsk.build_frame(length, seq, sync), True)
    step = RATE / bitrate
    n = round(len(bits) * step)
    which = np.minimum((np.arange(n) / step).astype(int), len(bits) - 1)
    return np.where(bits[which] == 1, 2_200.0, -2_200.0)


def _fsk2(folder, rev=1):
    return json.loads((folder / "analysis" / f"rev-{rev}" / "fsk2.json").read_text(encoding="utf-8"))["keyups"]


@pytest.mark.parametrize("bitrate", [450, 700, 1200])
@pytest.mark.parametrize("length", [16, 44, 128])
def test_profile_path_matches_the_legacy_path(bitrate, length):
    freq = _square(bitrate, length, 7)
    legacy = fsk.inspect(freq, RATE)
    profiled = fsk.inspect(freq, RATE, resolve_profile("bk4819-2fsk@1"))
    assert profiled == legacy
    assert profiled["crc_ok"], profiled
    assert profiled["crc"] == "ccitt-false"
    assert profiled["sequence"] == profiled["fields"]["seq"] == 7
    assert profiled["fields"]["frame_len"] == length
    assert profiled["fields"]["text"] == profiled["text"]
    assert profiled["bit_rate"] == pytest.approx(bitrate, rel=0.03)


def test_a_profile_with_another_sync_decodes_a_frame_built_with_it():
    body = _builtin_spec()
    sync = bytes.fromhex("A5C3E1F0")
    body.update(name="custom", sync=sync.hex())
    custom = parse_profile(body)
    freq = _square(1200, 44, 9, sync)
    found = fsk.inspect(freq, RATE, custom)
    assert found["crc_ok"], found
    assert found["fields"]["seq"] == 9
    # The built-in profile does not know that sync word.
    assert not fsk.inspect(freq, RATE, resolve_profile("bk4819-2fsk@1"))["sync_found"]


def _builtin_spec():
    return json.loads(Path(resolve_profile("bk4819-2fsk@1").source).read_text(encoding="utf-8"))


def test_a_gate_field_mismatch_rejects_the_frame_but_an_expect_only_adds_a_note():
    body = bytearray(fsk.build_payload(44, 5))
    body[0] = 2
    raw = fsk.append_crc(bytes(body))
    gated = resolve_profile("bk4819-2fsk@1")
    rejected = fsk.parse_body(raw, gated)
    assert rejected["length"] is None
    assert not rejected["crc_ok"]
    spec = _builtin_spec()
    spec["name"], spec["version"] = "relaxed", 3
    spec["fields"][0].pop("gate")
    accepted = fsk.parse_body(raw, parse_profile(spec))
    assert accepted["crc_ok"]
    assert accepted["field_notes"] == ["version 2, expected 1"]


def test_field_types_read_little_and_big_endian_numbers():
    spec = _builtin_spec()
    spec["name"], spec["version"] = "wide", 4
    spec["fields"].append({"name": "wide", "at": 2, "type": "u32be"})
    spec["fields"].append({"name": "raw", "at": 0, "type": "hex", "to": 4})
    found = fsk.parse_body(fsk.append_crc(fsk.build_payload(16, 0x0201)), parse_profile(spec))
    assert found["fields"]["seq"] == 0x0201
    assert found["fields"]["wide"] == 0x01024D4D
    assert found["fields"]["raw"] == "01100102"


@pytest.mark.parametrize("bitrate", [450, 700, 1200])
@pytest.mark.parametrize("length", [16, 44, 128])
def test_frames_through_the_whole_analysis(make_run, bitrate, length):
    iq = synthetic.fsk_burst(length, 12, bitrate, pad=0.4, seed=4)
    folder = make_run(iq)
    analyse_run(folder, 1)
    result = _fsk2(folder)["1"]
    values = result["values"]
    assert result["status"] == "ok"
    assert values["sync_found"]
    # The bench path (`dsp.core.analyse`, which also calls `fsk.inspect`) must agree.
    old = core.analyse(iq, {"sample_rate": 240_000, "offset_hz": 50_000.0})["segments"][0]["fsk"]
    assert values["crc_ok"] == old["crc_ok"]
    # A deliberate departure from the prototype: its 0.002 bit-clock step drifts over the 1,200 bits of a 128-byte
    # frame at 1200 bit/s, so `_search` retries on a finer grid when it finds a sync word but no passing CRC.
    assert values["crc_ok"], values
    assert values["crc"] == old["crc"] == "ccitt-false"
    assert values["fields"]["seq"] == old["sequence"] == 12
    assert values["text"] == old["text"]
    assert values["length"] == length
    assert values["bit_rate_nominal"] == bitrate
    assert values["profile"] == "bk4819-2fsk@1"
    assert values["profile_status"] == "inferred"
    assert "inferred" in result["notes"]
    assert values["tone_separation_hz"] == pytest.approx(4400, abs=300)
    assert values["bit_order"] == "msb"
    assert values["polarity"] == "high_is_1"


def test_a_verified_profile_drops_the_inferred_note(make_run, tmp_path):
    spec = _builtin_spec()
    spec.update(version=9, status="verified", verified_by="20261122-120000-free")
    folder = tmp_path / "data" / "decode-profiles"
    folder.mkdir(parents=True)
    (folder / "bk4819-2fsk@9.json").write_text(json.dumps(spec), encoding="utf-8")
    run = make_run(synthetic.fsk_burst(44, 3, 1200, pad=0.4, seed=4))
    analyse_run(run, 1, profiles=("bk4819-2fsk@9",), data_dir=tmp_path / "data")
    result = _fsk2(run)["1"]
    assert result["values"]["crc_ok"]
    assert result["values"]["profile_status"] == "verified"
    assert "inferred" not in result["notes"]


def test_an_unknown_profile_is_an_error_result_not_a_crash(make_run):
    run = make_run(synthetic.fsk_burst(44, 3, 1200, pad=0.4, seed=4))
    analyse_run(run, 1, profiles=("nope@1",))
    result = _fsk2(run)["1"]
    assert result["status"] == "error"
    assert "nope@1" in result["error"]
    summary = json.loads((run / "analysis/rev-1/summary.json").read_text())
    assert summary["errors"] == 1
    assert summary["keyups"][0]["decode"] is None
    assert (run / "analysis/rev-1/levels.json").exists()


def test_voice_does_not_look_like_fsk(make_run):
    iq = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, seed=3)
    folder = make_run(iq)
    analyse_run(folder, 1)
    values = _fsk2(folder)["1"]["values"]
    assert values["looks_like_fsk"] is False
    assert values["sync_found"] is False
    assert values["crc_ok"] is False
    assert values["fields"] == {}


@pytest.mark.parametrize("name", ["uv5r-131941.u8", "gd77-132456.u8"])
def test_neither_real_capture_holds_a_data_burst(make_run, name):
    folder = make_run(FIXTURES / name)
    analyse_run(folder, 1)
    found = _fsk2(folder)
    assert found
    assert all(not result["values"]["sync_found"] for result in found.values())


def test_the_best_profile_wins_when_several_are_listed(make_run, tmp_path):
    other = _builtin_spec()
    other.update(name="other", version=1, sync="A5C3E1F0")
    (tmp_path / "decode-profiles").mkdir()
    (tmp_path / "decode-profiles" / "other@1.json").write_text(json.dumps(other), encoding="utf-8")
    run = make_run(synthetic.fsk_burst(44, 3, 1200, pad=0.4, seed=4, sync=bytes.fromhex("A5C3E1F0")))
    analyse_run(run, 1, profiles=("bk4819-2fsk@1", "other@1"), data_dir=tmp_path)
    values = _fsk2(run)["1"]["values"]
    assert values["profile"] == "other@1"
    assert values["crc_ok"]


def test_a_long_key_up_is_not_searched_whole(make_run):
    voice = synthetic.tone_burst(25.0, 4.0, 100.0, 2000.0, 300.0, amp=50, seed=5)
    folder = make_run(voice)
    started = time.monotonic()
    analyse_run(folder, 1)
    assert time.monotonic() - started < 60
    result = _fsk2(folder)["1"]
    assert any("first 20 s" in note for note in result["notes"])


def test_the_finer_bit_clock_search_changes_only_what_the_coarse_one_missed(monkeypatch):
    easy, hard = _square(1200, 16, 7), _square(450, 44, 7)
    with_fine = fsk.inspect(easy, RATE), fsk.inspect(hard, RATE)
    monkeypatch.setattr(fsk, "FINE_SCALES", np.zeros(0))
    coarse_only = fsk.inspect(easy, RATE), fsk.inspect(hard, RATE)
    assert with_fine[0] == coarse_only[0]  # a frame the prototype grid decodes is reported unchanged
    assert not coarse_only[1]["crc_ok"] and with_fine[1]["crc_ok"]
