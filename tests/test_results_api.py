import os
import signal
import time

import pytest

from tests.conftest import FIXTURES
from tests.test_runs_api import authorize, make_client, wait_for_run


def _poll(client, ready, timeout=60):
    deadline = time.monotonic() + timeout
    run = None
    while time.monotonic() < deadline:
        run = client.get("/api/runs/current").json()
        if ready(run):
            return run
        time.sleep(0.1)
    pytest.fail(f"Timed out waiting for the analysis. Last run: {run}")


def test_results_routes_need_the_token(tmp_path):
    with make_client(tmp_path) as client:
        assert client.post("/api/runs/current/analyse", json={}).status_code == 401
        assert client.get("/api/runs/current/revs/1/summary").status_code == 401


def test_analyse_now_then_stop_writes_two_revisions(tmp_path):
    with make_client(tmp_path, demo_iq=FIXTURES / "uv5r-131941.u8") as client:
        authorize(client)
        assert client.post("/api/runs/current/analyse", json={}).status_code == 404
        # Stop by sample count between the two transmissions, even if the provisional worker is slow.
        ref = client.post("/api/runs", json={"label": "Results", "max_s": 7}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 3 * 240_000)
        assert client.post("/api/runs/current/analyse", json={}).status_code == 409

        assert client.post("/api/runs/current/analyse", json={"now": True}).status_code == 202
        run = _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 2)
        assert run["samples"] == 7 * 240_000
        first, final = run["analysis"]["revs"]
        assert first["rev"] == 1 and first["provisional"] is True
        assert 3 * 240_000 * 2 <= first["upto_bytes"] < run["bytes"]
        assert final["rev"] == 2 and final["provisional"] is False
        assert run["analysis"]["provisional"] is False
        provisional = client.get("/api/runs/current/revs/1/summary")
        assert provisional.status_code == 200
        assert provisional.headers["cache-control"] == "no-store"  # the `current` alias is never cacheable
        explicit = client.get(f"/api/runs/{ref['project']}/{ref['id']}/revs/1/summary")
        assert explicit.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert provisional.json()["provisional"] is True

        base = f"/api/runs/{ref['project']}/{ref['id']}/revs/2"
        summary = client.get(f"{base}/summary").json()
        assert summary["provisional"] is False
        assert [k["n"] for k in summary["keyups"]] == [1]
        keyup = client.get(f"{base}/keyups/1").json()
        assert keyup["results"]["levels"]["status"] == "ok"
        assert keyup["results"]["levels"]["values"]["silent"] is False
        capture = client.get("/api/runs/current/revs/2/capture").json()
        assert capture["name"] == "detector"
        assert client.get(f"{base}/keyups/9").status_code == 404
        assert client.get(f"/api/runs/{ref['project']}/{ref['id']}/revs/99/summary").status_code == 404
        assert client.get("/api/runs/default/..%2F..%2Fetc/revs/1/summary").status_code == 404
        assert client.get("/api/runs/default/nothing/revs/1/summary").status_code == 404
        assert client.post("/api/runs/current/analyse", json={"threshold_db": 99}).status_code == 422
        for bad in ("../x", "Levels", "", 5):
            assert client.post("/api/runs/current/analyse", json={"only": bad}).status_code == 422, bad

        assert client.post("/api/runs/current/analyse", json={}).status_code == 202
        run = _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 3)
        runs_dir = tmp_path / "runs" / ref["project"] / ref["id"] / "analysis"
        # The pointer moves to rev 3 before the lane has pruned the revisions it replaces: wait for the folder to settle.
        deadline = time.monotonic() + 10
        while sorted(p.name for p in runs_dir.iterdir()) != ["rev-2", "rev-3"] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert sorted(p.name for p in runs_dir.iterdir()) == ["rev-2", "rev-3"]


def test_killed_worker_is_a_job_error_and_keeps_the_previous_revision(tmp_path):

    with make_client(tmp_path, demo_iq=FIXTURES / "uv5r-131941.u8") as client:
        authorize(client)
        client.post("/api/runs", json={})
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 2 * 240_000)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        lane = client.app.state.wb.analysis
        assert client.post("/api/runs/current/analyse", json={}).status_code == 202
        deadline = time.monotonic() + 20
        while lane._process is None and time.monotonic() < deadline:
            time.sleep(0.005)
        os.killpg(lane._process.pid, signal.SIGKILL)
        while lane._active is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        jobs = client.app.state.wb.hub._state.snapshot()["jobs"]["value"]["analysis"]
        assert jobs["status"] == "error"
        assert client.get("/api/runs/current").json()["analysis"]["current_rev"] == 1
        assert client.get("/api/runs/current/revs/1/summary").status_code == 200


def test_analyse_accepts_one_analyser_to_re_run(tmp_path):
    with make_client(tmp_path, demo_iq=FIXTURES / "uv5r-131941.u8") as client:
        authorize(client)
        client.post("/api/runs", json={})
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 2 * 240_000)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        assert client.post("/api/runs/current/analyse", json={"only": "levels"}).status_code == 202
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 2)
        assert client.get("/api/runs/current/revs/2/summary").json()["keyups"]


@pytest.mark.parametrize("extension", ["wav", "mp3"])
def test_voice_selector_reads_the_named_analyser_in_a_mixed_revision(tmp_path, extension):
    from tests.fsk4_helpers import rev_dir

    with make_client(tmp_path) as client:
        ref = client.app.state.wb.recording.store.create("default", "free", {})
        directory = rev_dir(ref.dir)
        audio = {"fsk4": b"historical audio", "dmr": b"DMR audio", "m17": b"M17 audio"}
        for mode, data in audio.items():
            folder = directory / mode
            folder.mkdir(parents=True)
            (folder / f"k01-voice.{extension}").write_bytes(data)
        url = f"/api/runs/{ref.project}/{ref.id}/revs/1/voice/1.{extension}"
        assert client.get(url, params={"analyser": "dmr"}).status_code == 401
        authorize(client)
        assert client.get(url).content == audio["fsk4"]
        for mode, data in audio.items():
            response = client.get(url, params={"analyser": mode, "download": 1})
            assert response.status_code == 200 and response.content == data
            assert f"k01-voice.{extension}" in response.headers["content-disposition"]
        assert client.get(url, params={"analyser": "p25"}).status_code == 404
        assert client.get(url, params={"analyser": "../fsk4"}).status_code == 422


def test_timeline_wav_is_authenticated_and_revision_pinned(tmp_path):
    from tests.fsk4_helpers import rev_dir
    from workbench.analysis import revs, worker

    with make_client(tmp_path) as client:
        ref = client.app.state.wb.recording.store.create("default", "free", {})
        base = f"/api/runs/{ref.project}/{ref.id}/revs"
        for rev, audio in [(1, b"first timeline"), (2, b"second timeline")]:
            staging = revs.Staging(ref.dir, rev)
            result = {
                "name": "dmr",
                "status": "ok",
                "values": {},
                "voice_map": {"voice_timeline_file": "dmr/k01-listen.wav", "voice_timeline_t0_s": rev},
            }
            light = worker._offload_series(result, staging, 1, "dmr")
            assert "voice_map" not in light
            (staging.path / "dmr/k01-listen.wav").write_bytes(audio)
            (staging.path / "dmr/k01-voice.wav").write_bytes(b"primary voice")
            revs.write_rev(
                ref.dir,
                rev,
                {"dmr.json": {"keyups": {"1": light}}},
                provisional=False,
                upto_bytes=None,
                staging=staging,
            )
        selector = {"analyser": "dmr", "timeline": "1"}
        url = f"{base}/1/voice/1.wav"
        assert client.get(url, params=selector).status_code == 401
        assert client.get(f"{base}/1/keyups/1").status_code == 401
        authorize(client)
        first = client.get(url, params={**selector, "download": "1"})
        assert first.status_code == 200 and first.content == b"first timeline"
        assert first.headers["content-type"] == "audio/wav"
        assert "k01-listen.wav" in first.headers["content-disposition"]
        assert first.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert client.get(f"{base}/2/voice/1.wav", params=selector).content == b"second timeline"
        assert client.get(url, params={"analyser": "dmr"}).content == b"primary voice"
        assert client.get(f"{base}/1/keyups/1").json()["results"]["dmr"]["voice_map"]["voice_timeline_t0_s"] == 1
        assert client.get(url, params={"timeline": "1"}).status_code == 422
        for mode in ("am", "ssb", "fsk4", "../dmr"):
            assert client.get(url, params={**selector, "analyser": mode}).status_code == 422
        assert client.get(url, params={**selector, "timeline": "yes"}).status_code == 422
        assert client.get(url, params={**selector, "analyser": "p25"}).status_code == 404
        outside = tmp_path / "outside.wav"
        outside.write_bytes(b"outside")
        (rev_dir(ref.dir) / "dmr/k02-listen.wav").symlink_to(outside)
        assert client.get(f"{base}/1/voice/2.wav", params=selector).status_code == 404


def test_preferred_decode_orders_sync_analogue_diagnostics_and_fallback():
    from workbench.analysis.worker import PER_KEYUP, _preferred_decode

    by_name = {name: {} for name in PER_KEYUP}

    def put(name, **values):
        by_name[name]["1"] = {"status": "ok", "values": values}

    def selected():
        return _preferred_decode(by_name, "1")

    assert selected() is None
    put("nxdn", sync=False, nxdn_frames=0)
    assert selected() == {"mode": "nxdn", "values": {}, "sync": False}
    put("p25", sync=False)
    assert selected()["mode"] == "nxdn"
    put("m17", sync=False)
    assert selected()["mode"] == "m17"
    put("am")
    assert selected()["mode"] == "am"
    put("fm")
    assert selected()["mode"] == "fm"
    put("lora", sync=True, lora_sf=8, lora_bw_hz=62500, lora_crc_ok=True, lora_frames=2)
    assert selected()["mode"] == "lora"
    put("p25", p25_frames=1, p25_nac=659)
    assert selected()["mode"] == "p25"
    put("nxdn", nxdn_frames=1, nxdn_rate=48)
    assert selected()["mode"] == "nxdn"
    put("dmr", dmr_sync_found=True)
    assert selected()["mode"] == "dmr"
    put("m17", m17_sync_found=True)
    assert selected()["mode"] == "m17"
    put("fsk2", sync_found=True, crc_ok=True)
    assert selected()["mode"] == "fsk2"
    put("fsk2", sync_found=False)
    put("m17", sync=False, m17_sync_found=True)
    assert selected()["mode"] == "dmr"  # explicit no-sync overrides misleading evidence


def test_skip_visibility_is_frozen_for_carried_gates():
    from workbench.analysis.worker import _skip_visibility

    files = {
        "m17.json": {"keyups": {}, "skipped": {"1": "no sync"}},
        "fm.json": {"keyups": {"2": {"status": "ok"}}, "skipped": {"1": "digital"}},
        "am.json": {"keyups": {"2": {"status": "error"}}, "skipped": {"1": "weak"}},
    }
    first = _skip_visibility(files, {"m17": {"mode": "detect"}}, set(), None)
    assert first == ["m17", "fm"]
    carried = _skip_visibility(files, {"am": {"mode": "expect"}}, {"m17", "fm"}, {"skip_visibility": first})
    assert carried == ["m17", "fm", "am"]
    assert _skip_visibility(files, {}, {"m17", "fm"}, {"skip_visibility": []}) == []


def test_keyup_skip_visibility_uses_revision_or_historical_rules(tmp_path):
    import json

    from tests.fsk4_helpers import rev_dir

    with make_client(tmp_path) as client:
        authorize(client)
        ref = client.app.state.wb.recording.store.create("default", "free", {})
        directory = rev_dir(ref.dir)
        directory.mkdir(parents=True)
        (directory / "levels.json").write_text(
            json.dumps({"keyups": {"1": {"name": "levels", "status": "ok", "values": {}}}})
        )
        (directory / "m17.json").write_text(json.dumps({"keyups": {}, "skipped": {"1": "no sync"}}))
        (directory / "fm.json").write_text(json.dumps({"keyups": {}, "skipped": {"1": "digital"}}))
        for name in ("nxdn", "p25"):
            (directory / f"{name}.json").write_text(json.dumps({"keyups": {}, "skipped": {"1": "no frame"}}))
        summary = directory / "summary.json"
        url = f"/api/runs/{ref.project}/{ref.id}/revs/1/keyups/1"
        summary.write_text(json.dumps({"skip_visibility": ["m17", "fm", "nxdn", "p25"]}))
        assert client.get(url).json()["skipped"] == {
            "m17": "no sync",
            "fm": "digital",
            "nxdn": "no frame",
            "p25": "no frame",
        }
        summary.write_text(json.dumps({"skip_visibility": []}))
        assert "skipped" not in client.get(url).json()
        record_path = ref.dir / "run.json"
        record = json.loads(record_path.read_text())
        record["project_snapshot"] = {"manifest": {"analysers": {"m17": {}}}}
        record_path.write_text(json.dumps(record))
        assert "skipped" not in client.get(url).json()  # the frozen policy wins over later settings
        summary.write_text("{}")  # historical revisions do not expose FM or an irrelevant M17 skip
        assert client.get(url).json()["skipped"] == {"m17": "no sync"}


def test_targeted_reanalysis_carries_skip_visibility(tmp_path):
    import json

    from tests.fsk4_helpers import analyse_to, load
    from workbench.analysis.worker import analyse_run
    from workbench.sdk import synthetic

    iq = synthetic.fsk4_burst(0.6, 0.3, seed=5)
    folder = analyse_to(tmp_path, iq, manifest={"analysers": {"nxdn": {"mode": "detect"}}}, export=False)
    before = load(folder, "summary.json")["skip_visibility"]
    assert "nxdn" in before
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    record["project_snapshot"]["manifest"]["analysers"] = {}
    record_path.write_text(json.dumps(record))
    analyse_run(folder, 2, only="levels", export=False)
    assert "nxdn" in load(folder, "summary.json", 2)["skip_visibility"]
    assert load(folder, "nxdn.json", 2) == load(folder, "nxdn.json")
