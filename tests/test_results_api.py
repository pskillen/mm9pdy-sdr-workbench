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
        ref = client.post("/api/runs", json={"label": "Results"}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 3 * 240_000)
        assert client.post("/api/runs/current/analyse", json={}).status_code == 409

        assert client.post("/api/runs/current/analyse", json={"now": True}).status_code == 202
        run = _poll(client, lambda run: run["analysis"]["current_rev"] if "analysis" in run else False)
        assert run["analysis"]["provisional"] is True
        assert run["analysis"]["upto_bytes"] >= 3 * 240_000 * 2
        provisional = client.get("/api/runs/current/revs/1/summary")
        assert provisional.status_code == 200
        assert provisional.headers["cache-control"] == "no-store"  # the `current` alias is never cacheable
        explicit = client.get(f"/api/runs/{ref['project']}/{ref['id']}/revs/1/summary")
        assert explicit.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert provisional.json()["provisional"] is True

        assert client.post("/api/runs/current/stop").status_code == 204
        run = _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 2)
        assert run["analysis"]["provisional"] is False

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
