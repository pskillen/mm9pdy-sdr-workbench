"""DTMF integration, intent and revision behaviour."""

import json
import resource
import time

import numpy as np
import pytest

from scripts.demo_shot import dtmf_iq
from tests.fsk4_helpers import analyse_to, load, whole
from workbench.analysis.builtins import declared, dtmf, intent
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.worker import _preferred_decode, analyse_keyup, analyse_run
from workbench.project.schema import Manifest
from workbench.server.routes_results import _available
from workbench.store.export import _MODE_COLUMN_VALUES


def test_intent_catalog_schema_and_export():
    assert intent("dtmf", {}) == "off"
    assert intent("dtmf", {}, named=True) == "expect"
    assert intent("dtmf", {"dtmf": {"mode": "off"}}, named=True) == "off"
    assert intent("dtmf", {"dtmf": {"mode": "detect"}}) == "detect"
    assert "dtmf" in _available({})
    assert "dtmf" not in _available({"project_snapshot": {"manifest": {"analysers": {"dtmf": {"mode": "off"}}}}})
    row = next(row for row in declared() if row["name"] == "dtmf")
    assert {v["name"] for v in row["values"]} == {"dtmf_digits", "dtmf_count"}
    assert _MODE_COLUMN_VALUES["dtmf"] == ("dtmf_digits", "dtmf_count")
    from tests.test_project_schema import MINIMAL

    assert (
        Manifest.model_validate({**MINIMAL, "analysers": {"dtmf": {"mode": "detect"}}}).analysers["dtmf"].mode
        == "detect"
    )


def test_worker_fixture_opt_in_named_reruns_and_snapshot(tmp_path):
    folder = analyse_to(tmp_path, dtmf_iq(), manifest={"analysers": {}}, export=False)
    assert not (folder / "analysis/rev-1/dtmf.json").exists()
    analyse_keyup(folder, 2, base_rev=1, number=1, analyser="dtmf", export=False)
    result = whole(folder, 2, analyser="dtmf")[0]["1"]
    assert result["values"] == {"dtmf_digits": "D661D", "dtmf_count": 5}
    assert len(result["table"]["rows"]) == 5
    assert result["table"]["rows"][0][1] > 0.5
    assert load(folder, "summary.json", 2)["keyups"][0]["decode_mode"]["mode"] == "dtmf"
    analyse_run(folder, 3, only="dtmf", export=False)
    assert whole(folder, 3, analyser="dtmf")[0]["1"]["values"]["dtmf_digits"] == "D661D"
    record = json.loads((folder / "run.json").read_text())
    assert record["project_snapshot"]["manifest"]["analysers"] == {}


def test_explicit_off_and_no_digits(tmp_path):
    folder = analyse_to(tmp_path, dtmf_iq(), manifest={"analysers": {"dtmf": {"mode": "off"}}}, export=False)
    assert not (folder / "analysis/rev-1/dtmf.json").exists()
    with pytest.raises(ValueError, match="off"):
        analyse_run(folder, 2, only="dtmf", export=False)
    key = KeyAudio(np.ones(48000, dtype=np.complex64), 0, 0, 48000)
    for expect in (False, True):
        assert dtmf.run(key, expect=expect)["values"] == {"dtmf_digits": "", "dtmf_count": 0}


def test_framed_protocol_priority_and_invalid_sequence():
    modes = ("fsk2", "m17", "dmr", "nxdn", "p25", "meshtastic", "meshcore", "lora", "fm", "am", "ssb")
    by_name = {mode: {} for mode in modes}
    by_name["dtmf"] = {"1": {"status": "ok", "values": {"dtmf_digits": "D661D", "dtmf_count": 5}}}
    assert _preferred_decode(by_name, "1")["mode"] == "dtmf"
    by_name["fsk2"]["1"] = {"status": "ok", "values": {"sync_found": True, "crc_ok": True}}
    assert _preferred_decode(by_name, "1")["mode"] == "fsk2"
    by_name["textk5"] = {"1": {"status": "ok", "values": {"sync": True, "textk5_ok": True}}}
    assert _preferred_decode(by_name, "1")["mode"] == "textk5"
    by_name["textk5"] = {}
    by_name["fsk2"] = {}
    # A confirmed dPMR key-up is preferred over DTMF, after NXDN; a dPMR diagnostic without sync is not.
    by_name["dpmr"] = {"1": {"status": "ok", "values": {"dpmr_frames": 4, "dpmr_colour_number": 1, "dpmr_cch_ok": 4}}}
    assert _preferred_decode(by_name, "1") == {"mode": "dpmr", "values": {"dpmr_colour_number": 1}}
    by_name["nxdn"]["1"] = {"status": "ok", "values": {"nxdn_frames": 2}}
    assert _preferred_decode(by_name, "1")["mode"] == "nxdn"
    by_name["nxdn"] = {}
    by_name["dpmr"]["1"]["values"] = {"sync": False, "dpmr_frames": 0}
    assert _preferred_decode(by_name, "1")["mode"] == "dtmf"
    del by_name["dpmr"]  # a revision from before dPMR has no entry for it
    by_name["dtmf"]["1"]["values"]["dtmf_digits"] = "bogus"
    assert _preferred_decode(by_name, "1") is None


@pytest.mark.slow
def test_120_second_keyup_cost():
    baseline = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    n = 120 * 48000
    key = KeyAudio(np.ones(n, np.complex64), 0, 0, n)
    started = time.monotonic()
    result = dtmf.run(key, expect=True)
    elapsed = time.monotonic() - started
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - baseline
    print(f"120 s DTMF: {elapsed:.2f}s, peak increase {peak / 1024:.1f} MiB")
    assert result["values"]["dtmf_count"] == 0
    assert peak < 512 * 1024
    assert elapsed < 120


def test_enabled_mode_shares_key_audio(tmp_path, monkeypatch):
    from workbench.analysis import keyup_audio

    original = keyup_audio.load
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(keyup_audio, "load", counted)
    folder = analyse_to(tmp_path, dtmf_iq(), manifest={"analysers": {"dtmf": {"mode": "detect"}}}, export=False)
    assert len(calls) == 1
    assert whole(folder, analyser="dtmf")[0]["1"]["values"]["dtmf_digits"] == "D661D"


def test_results_api_restores_digit_table(tmp_path):
    from tests.test_runs_api import authorize, make_client

    with make_client(tmp_path) as client:
        authorize(client)
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        dtmf_iq().tofile(ref.dir / "iq.u8")
        store.update(
            ref,
            state="stopped",
            dongle={"sample_rate": 240000, "offset_hz": 50000},
            project_snapshot={"manifest": {"analysers": {"dtmf": {"mode": "detect"}}}},
        )
        analyse_run(ref.dir, 1, export=False)
        base = f"/api/runs/{ref.project}/{ref.id}"
        response = client.get(f"{base}/revs/1/keyups/1")
        assert response.status_code == 200
        result = response.json()["results"]["dtmf"]
        assert result["values"]["dtmf_digits"] == "D661D"
        assert len(result["table"]["rows"]) == 5
        assert "dtmf" in client.get(f"{base}/revs/1/keyups/1/analysers").json()["analysers"]


def test_api_refuses_named_request_when_explicitly_off(monkeypatch):
    from types import SimpleNamespace

    from workbench.server import routes_results

    monkeypatch.setattr(routes_results, "_resolve", lambda *args: object())
    monkeypatch.setattr(routes_results, "_project_analysers", lambda ref: {"dtmf": {"mode": "off"}})
    response = routes_results._analyse(SimpleNamespace(), routes_results.AnalyseRequest(only="dtmf"), "default")
    assert response.status_code == 409
