import json
import wave

import numpy as np
import pytest

from tests.fsk4_helpers import build_run, load, rev_dir, whole
from workbench.analysis.builtins import am, ssb
from workbench.analysis.worker import analyse_run, retest_run
from workbench.sdk import synthetic


def test_automatic_modes_offload_plots_and_wavs_and_carry_them_forward(tmp_path):
    iq = np.concatenate(
        [
            synthetic.am_voice(1.0),
            synthetic.ssb_voice(1.0, sideband="lsb", pauses=False),
            synthetic.fm_voice(1.0),
        ]
    )
    folder = build_run(tmp_path, iq)
    analyse_run(folder, 1)
    assert load(folder, "summary.json")["errors"] == 0
    assert load(folder, "fm.json")["keyups"]["3"]["status"] == "ok"

    for mode, n in (("am", "1"), ("ssb", "2")):
        body = load(folder, f"{mode}.json")
        assert set(body["skipped"]) == {"1", "2", "3"} - {n}
        assert all(body["skipped"].values())
        (light,) = body["keyups"].values()
        assert light["series"] == [] and light["series_file"] == f"{mode}/k0{n}.json"
        result = load(folder, light["series_file"])
        assert result["series"] and result["values"] == light["values"]
        assert result["values"]["voice_file"] == f"k0{n}-voice.wav"
        with wave.open(str(rev_dir(folder) / mode / result["values"]["voice_file"])) as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16_000, 1, 2)
            assert wav.getnframes() / wav.getframerate() == pytest.approx(result["values"]["voice_seconds"], abs=0.001)
    assert load(folder, "ssb/k02.json")["values"]["sideband_source"] == "detected"

    analyse_run(folder, 2, only="ssb")
    assert load(folder, "ssb.json", 2)["expect"] is True
    retest_run(folder, 3)
    for before, after in ((1, 2), (2, 3)):
        previous, current = rev_dir(folder, before), rev_dir(folder, after)
        for path in previous.rglob("*"):
            relative = path.relative_to(previous)
            if path.is_file() and path.name not in {"summary.json", "meta.json", "table.json", "tests.json"}:
                if after == 2 and relative.parts[0] in {"ssb", "ssb.json"}:
                    continue
                assert (current / relative).read_bytes() == path.read_bytes(), relative


@pytest.mark.parametrize("mode", ["am", "ssb"])
@pytest.mark.parametrize("settings", [{"enabled": False}, {"enabled": True}, {"mode": "expect", "enabled": False}])
def test_expect_entries_and_named_reruns_relax_the_gate(tmp_path, mode, settings):
    if mode == "am":
        iq = synthetic.am_voice(0.7, depth=0)
        options = {}
    else:
        iq = synthetic.ssb_voice(0.7, sideband="lsb", tones=((1010, 1),), pauses=False)
        options = {"sideband": "lsb"}
    folder = build_run(tmp_path, iq, manifest={"analysers": {mode: {**settings, "options": options}}})
    analyse_run(folder, 1)
    auto, skipped = whole(folder, analyser=mode)
    if settings.get("mode") == "expect":
        assert set(auto) == {"1"} and not skipped
        assert load(folder, f"{mode}.json")["expect"] is True
    else:
        assert not auto and skipped["1"]
        assert "expect" not in load(folder, f"{mode}.json")
    analyse_run(folder, 2, only=mode)
    results, skipped = whole(folder, 2, analyser=mode)
    assert not skipped and load(folder, f"{mode}.json", 2)["expect"] is True
    for result in (*auto.values(), *results.values()):
        if mode == "am":
            assert "carrier_dbfs" in result["values"]
            assert "voice_file" not in result["values"]
        else:
            assert result["values"]["sideband"] == "lsb"
            assert result["values"]["sideband_source"] == "project"


@pytest.mark.parametrize("option", [None, 12, ["audio_bw_hz"], {"audio_bw_hz": True, "sideband": ["lsb"], "n": 9}])
def test_malformed_snapshot_options_use_defaults(tmp_path, option):
    iq = synthetic.ssb_voice(0.8, pauses=False)
    folder = build_run(tmp_path, iq, manifest={"analysers": {"ssb": {"options": option}, "am": False}})
    analyse_run(folder, 1)
    assert load(folder, "summary.json")["errors"] == 0
    result = load(folder, "ssb/k01.json")
    assert result["values"]["sideband_source"] == "detected"
    assert result["values"]["voice_file"] == "k01-voice.wav"
    assert load(folder, "am.json")["skipped"]["1"]


@pytest.mark.parametrize(("module", "voice"), [(am, synthetic.am_voice), (ssb, synthetic.ssb_voice)])
def test_cap_and_gap_notes_reach_the_stored_result(tmp_path, monkeypatch, module, voice):
    monkeypatch.setattr(module.dsp, "MAX_ANALYSED_S", 1)
    folder = build_run(tmp_path, voice(1.3, pauses=False))
    (folder / "rec.json").write_text(json.dumps({"gaps": [{"at_s": 2.05, "missing_samples": 24_000}]}))
    analyse_run(folder, 1, only=module.NAME)
    result = load(folder, f"{module.NAME}/k01.json")
    assert result["values"]["analysed_s"] == 0.96
    assert "Only the first 1 s of the key-up was analysed." in result["notes"]
    assert "Samples may be missing near this key-up." in result["notes"]


def test_an_analog_error_is_isolated(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("Unable to measure AM")

    monkeypatch.setattr(am, "run", fail)
    folder = build_run(tmp_path, synthetic.ssb_voice(1.0, pauses=False))
    analyse_run(folder, 1)
    assert load(folder, "am.json")["keyups"]["1"]["status"] == "error"
    assert load(folder, "ssb.json")["keyups"]["1"]["status"] == "ok"
    assert load(folder, "summary.json")["errors"] == 1


def test_speech_pauses_joined_by_project_detector_hang(tmp_path):
    iq = synthetic.ssb_voice(1.6, sideband="lsb", pauses=((0.2, 0.3), (0.5, 0.75), (0.95, 1.35)), seed=23)
    folder = build_run(tmp_path, iq, manifest={"analysers": {"detector": {"options": {"hang_s": 1}}}})
    analyse_run(folder, 1)
    summary = load(folder, "summary.json")
    assert len(summary["keyups"]) == 1
    assert summary["keyups"][0]["length_s"] > 1
    result, _ = whole(folder, analyser="ssb")
    assert result["1"]["values"]["voice_file"]


def test_automatic_lsb_wins_when_fm_also_succeeds(tmp_path):
    iq = np.concatenate([synthetic.ssb_voice(1.0, sideband="lsb", pauses=False), synthetic.fm_voice(1.0)])
    folder = build_run(tmp_path, iq)
    analyse_run(folder, 1)

    assert load(folder, "fm.json")["keyups"]["1"]["status"] == "ok"
    assert load(folder, "ssb/k01.json")["auto_mode_match"] is True
    assert load(folder, "ssb.json")["keyups"]["1"]["auto_mode_match"] is True
    first, second = load(folder, "summary.json")["keyups"]
    assert first["decode_mode"] == {"mode": "ssb", "values": {"sideband": "lsb"}}
    assert second["decode_mode"]["mode"] == "fm"


@pytest.mark.parametrize(("mode", "options"), [("am", {}), ("ssb", {"sideband": "lsb"})])
def test_relaxed_analogue_does_not_claim_an_automatic_match(tmp_path, mode, options):
    iq = (
        synthetic.am_voice(0.7, depth=0)
        if mode == "am"
        else synthetic.ssb_voice(0.7, sideband="lsb", tones=((1010, 1),), pauses=False)
    )
    folder = build_run(tmp_path, iq, manifest={"analysers": {mode: {"mode": "expect", "options": options}}})
    analyse_run(folder, 1)
    results, skipped = whole(folder, analyser=mode)
    assert not skipped
    assert results["1"]["status"] == "ok"
    assert results["1"]["auto_mode_match"] is False
