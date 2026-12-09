import errno
import json
import os
import subprocess
import time
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from workbench.config import Config
from workbench.live import LiveTail
from workbench.server.app import create_app
from workbench.server.recording import RecordingController, RecordingError, RunRequest
from workbench.store import runs
from workbench.store.disk import DiskCapError


def make_client(tmp_path, *, demo_iq=None, **settings):
    app = create_app(Config(data_dir=tmp_path, **settings), demo=True, demo_iq=demo_iq)
    return TestClient(
        app, base_url="http://127.0.0.1:49152", backend_options={"use_uvloop": find_spec("uvloop") is not None}
    )


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as client:
        yield client


def authorize(client):
    client.headers["Authorization"] = f"Bearer {client.app.state.wb.tokens.current()}"


def wait_for_run(client, ready):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        run = client.get("/api/runs/current").json()
        if ready(run):
            return run
        time.sleep(0.025)
    pytest.fail(f"Timed out waiting for recording state. Last response was {run}")


def test_authentication_required_for_all_run_routes(client):
    for path in ("/api/runs/current", "/api/dongle/defaults"):
        assert client.get(path).status_code == 401
    for path in ("/api/runs", "/api/runs/current/stop", "/api/runs/current/markers"):
        assert client.post(path, json={}).status_code == 401


def test_start_mark_stop_and_read_demo(client, tmp_path):
    authorize(client)
    assert client.get("/api/runs/current").json() is None
    defaults = client.get("/api/dongle/defaults").json()
    assert defaults["sample_rate"] == 240000
    assert defaults["frequency_hz"] == 433400000
    with client.websocket_connect(
        "ws://127.0.0.1:49152/api/ws", headers={"Authorization": client.headers["Authorization"]}
    ) as ws:
        state = ws.receive_json()["state"]
        assert state["recording"]["value"]["state"] == "idle"
        assert state["error"]["value"] is None
    response = client.post("/api/runs", json={"frequency": "433.4M", "gain": 0, "label": "Bench"})
    assert response.status_code == 200
    ref = response.json()
    assert ref["project"] == "default"
    folder = tmp_path / "runs" / ref["project"] / ref["id"]
    assert (folder / "results").is_dir()
    assert (folder / "run.json").is_file()
    assert client.post("/api/runs", json={}).json() == {"error": "One run at a time: stop the current run first"}
    assert client.post("/api/runs", json={}).status_code == 409

    run = wait_for_run(client, lambda run: run and run["rec"] and run["rec"]["samples"] > 0)
    assert run["state"] == "recording"
    assert run["dongle"]["gain"] == "auto"
    assert "21–27 %" in run["recorder"]["warnings"][0]
    assert run["tune_hz"] == 433350000
    assert run["label"] == "Bench"

    mark = client.post("/api/runs/current/markers", json={"key": "1", "nonce": "mark-1"}).json()
    assert mark["label"] == "Voice (marker)"
    assert mark["t"] >= 0
    assert client.post("/api/runs/current/markers", json={"text": "Other", "nonce": "mark-1"}).json() == mark

    assert client.post("/api/runs/current/stop").status_code == 204
    run = client.get("/api/runs/current").json()
    assert run["state"] == run["rec"]["state"] == "stopped"
    assert run["marks"] == [mark]
    assert client.post("/api/runs/current/markers", json={"nonce": "mark-1"}).json() == mark
    assert client.post("/api/runs/current/markers", json={"nonce": "mark-2"}).status_code == 409
    assert run["bytes"] == run["samples"] * 2 == (folder / "iq.u8").stat().st_size
    assert (folder / "iq.u8").stat().st_mode & 0o777 == 0o444
    assert client.post("/api/runs/current/stop").status_code == 409


def test_marker_time_includes_the_first_buffers_duration(client):
    authorize(client)
    assert client.post("/api/runs", json={}).status_code == 200
    rec = wait_for_run(client, lambda run: run and run["rec"] and run["rec"]["first_buffer_unix"])["rec"]
    lead = rec["first_buffer_samples"] / 240_000
    assert lead > 0.05
    before = time.time() - rec["first_buffer_unix"] + lead
    mark = client.post("/api/runs/current/markers", json={"nonce": "clock"}).json()
    after = time.time() - rec["first_buffer_unix"] + lead
    assert before <= mark["t"] <= after
    assert client.post("/api/runs/current/stop").status_code == 204


@pytest.mark.parametrize(
    "body",
    [
        {"frequency": True},
        {"frequency": "wrong"},
        {"gain": -1},
        {"digital_agc": 1},
        {"ppm": 201},
        {"sample_rate": 300001},
        {"sample_rate": 900000},
        {"max_s": 3601},
    ],
)
def test_start_rejects_invalid_settings(client, body):
    authorize(client)
    assert client.post("/api/runs", json=body).status_code == 422


def test_start_rejects_full_cap(tmp_path):
    with make_client(tmp_path, disk_cap_bytes=1000) as client:
        authorize(client)
        response = client.post("/api/runs", json={})
        assert response.status_code == 409
        assert "disk cap" in response.json()["error"]
        assert not (tmp_path / "runs").exists()


def test_recording_stops_at_cap(tmp_path):
    with make_client(tmp_path, disk_cap_bytes=2_065_536) as client:
        authorize(client)
        assert client.post("/api/runs", json={}).status_code == 200
        run = wait_for_run(client, lambda run: run and run["state"] == "stopped")
        assert run["samples"] == 32768
        assert run["bytes"] == 65536


def test_empty_start_failure_is_refused_and_discarded(tmp_path):
    with make_client(tmp_path, demo_iq=tmp_path / "missing.u8") as client:
        authorize(client)
        response = client.post("/api/runs", json={})
        assert response.status_code == 409 and "demo IQ" in response.json()["error"]
        assert not (tmp_path / "runs" / "default").exists()
        assert client.get("/api/runs/current").json() is None


@pytest.mark.parametrize("retry_endpoint", ["/api/runs/current/stop", "/api/runs"])
def test_failed_final_write_keeps_terminal_state_and_blocks_start(client, tmp_path, monkeypatch, retry_endpoint):
    authorize(client)
    hub = client.app.state.wb.hub
    publish = Mock(wraps=hub.publish_state)
    monkeypatch.setattr(hub, "publish_state", publish)
    ref = client.post("/api/runs", json={}).json()
    folder = tmp_path / "runs" / ref["project"] / ref["id"]
    path = folder / "run.json"
    run = wait_for_run(client, lambda run: run and run["rec"] and run["rec"]["samples"] > 0)
    pid = run["recorder"]["pid"]
    assert run["recorder"]["pgid"] == os.getpgid(pid) == pid

    write_json = runs.write_json
    attempted = []

    def fail_terminal_write(target, record):
        if target == path and record["state"] == "stopped":
            assert (folder / "iq.u8").stat().st_mode & 0o777 == 0o444
            attempted.append(record.copy())
            if len(attempted) < 3:
                raise OSError(errno.ENOSPC, "injected metadata failure")
        return write_json(target, record)

    monkeypatch.setattr(runs, "write_json", fail_terminal_write)
    # A saved finish queues the run's analysis, whose commit rewrites run.json (state "stopped") about a second
    # later on a slow machine: keep that second writer out of the count.
    monkeypatch.setattr(client.app.state.wb.recording, "on_stopped", None)
    assert client.post("/api/runs/current/stop").status_code == 204
    assert len(attempted) == 1
    part, value = publish.call_args.args
    assert part == "error" and "Could not save the recording status" in value["message"]
    assert json.loads(path.read_text())["state"] == "recording"
    run = client.get("/api/runs/current").json()
    assert run["state"] == "stopped"
    assert run["bytes"] == (folder / "iq.u8").stat().st_size
    assert (folder / "iq.u8").stat().st_mode & 0o777 == 0o444

    blocked = client.post("/api/runs", json={})
    assert blocked.status_code == 409
    assert "Could not save the recording status" in blocked.json()["error"]
    assert len(list(folder.parent.iterdir())) == 1

    retried = client.post(retry_endpoint, json={})
    assert retried.status_code == (204 if retry_endpoint.endswith("/stop") else 200)
    assert attempted == [attempted[0]] * 3
    assert json.loads(path.read_text()) == attempted[0]


def test_start_checks_free_space_on_the_project_directory(tmp_path, monkeypatch):
    controller = RecordingController(Config(data_dir=tmp_path), Mock(), demo=True, demo_iq=None)
    controller.startup()
    project_dir = tmp_path / "runs" / "default"
    project_dir.mkdir(parents=True)
    checked = []

    def statvfs(path):
        path = Path(path)
        assert path.is_dir()
        checked.append(path)
        return SimpleNamespace(f_bavail=0 if path == project_dir else 10000, f_frsize=4096)

    monkeypatch.setattr(os, "statvfs", statvfs)
    with pytest.raises(DiskCapError, match="Not enough free disk space"):
        controller.start(RunRequest())
    assert checked and set(checked) == {project_dir}
    assert not list(project_dir.iterdir())


def test_gap_status_reports_cumulative_duration_count_and_latest_time(tmp_path):
    hub = Mock()
    controller = RecordingController(Config(data_dir=tmp_path), hub, demo=True, demo_iq=None)
    controller.startup()
    controller._publish(
        "recording",
        rec={"gaps": [{"at_s": 240, "missing_samples": 24000}, {"at_s": 761, "missing_samples": 48000}]},
    )
    _, recorder = hub.publish_state.call_args_list[-2].args
    assert recorder["gapless"] == {"ok": False, "count": 2, "missing_s": 0.3, "at_s": 761}


def test_failed_watcher_startup_stops_the_recorder_and_settles_the_run(tmp_path, monkeypatch):
    controller = RecordingController(Config(data_dir=tmp_path), Mock(), demo=True, demo_iq=None)
    controller.startup()
    children = []
    popen = subprocess.Popen

    def spy(*args, **kwargs):
        children.append(popen(*args, **kwargs))
        return children[-1]

    def fail(self, run=None):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(subprocess, "Popen", spy)
    monkeypatch.setattr(LiveTail, "start", fail)
    with pytest.raises(RecordingError, match="Could not start the recorder"):
        controller.start(RunRequest())
    [child] = children
    assert child.poll() is not None
    assert controller._active is None
    assert controller._pending_finish is None or controller._pending_finish.changes is not None
    # A later run can start, so nothing is left blocking the controller.
    monkeypatch.undo()
    controller.start(RunRequest(max_s=1))
    controller.stop()


def test_a_busy_dongle_fails_a_free_start_with_409_and_leaves_no_runs_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_DEMO_FAIL", "busy")
    with make_client(tmp_path) as client:
        authorize(client)
        response = client.post("/api/runs", json={})
        assert response.status_code == 409 and "Dongle busy" in response.json()["error"]
        assert client.get("/api/runs/current").json() is None
        assert client.get("/api/runs").json() == []
        assert not (tmp_path / "runs" / "default").exists()


def test_stop_during_a_free_start_finishes_the_run_once_and_leaves_recording_usable(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("WORKBENCH_DEMO_START_DELAY", "3")  # the recorder holds before its first buffer
    with make_client(tmp_path) as client:
        authorize(client)
        with ThreadPoolExecutor(1) as pool:
            starting = pool.submit(client.post, "/api/runs", json={})
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:  # provably waiting: the run exists and has no samples yet
                wb = client.app.state.wb.recording
                if wb._active is not None and wb._active.arming and wb._read_rec(wb._active.ref) is None:
                    break  # the recorder is held: no first buffer, and the start is waiting for it
                time.sleep(0.01)
            else:
                pytest.fail("the start never reached the waiting state")
            assert client.post("/api/runs/current/stop").status_code == 204
            started = starting.result(timeout=10)
        assert started.status_code == 200, started.text  # the normal stopped result, not 409
        assert client.get("/api/runs/current").status_code == 200
        monkeypatch.setenv("WORKBENCH_DEMO_START_DELAY", "0")
        again = client.post("/api/runs", json={})
        assert again.status_code == 200, again.text
        wait_for_run(client, lambda run: run and run["rec"] and run["rec"]["samples"] > 0)
        assert client.post("/api/runs/current/stop").status_code == 204


def test_free_run_frequency_model_accepts_hf_and_rejects_below_range():
    from pydantic import ValidationError

    assert RunRequest(frequency=7.15).frequency == 7_150_000
    with pytest.raises(ValidationError, match="between 500 kHz and 1.7 GHz"):
        RunRequest(frequency="400k")


def test_live_on_air_reads_the_detector_of_the_active_recording_only(tmp_path):
    controller = RecordingController(Config(data_dir=tmp_path), Mock(), demo=True, demo_iq=None)
    assert controller.live_on_air() is False and controller.live_on_air("p/r1") is False  # nothing recording
    live = Mock()
    live.keyed.return_value = True
    controller._active = SimpleNamespace(ref=runs.RunRef("p", "r1", tmp_path), live=live)
    assert controller.live_on_air("p/r1") is True and controller.live_on_air() is True
    assert controller.live_on_air("p/r2") is False and controller.live_on_air("q/r1") is False
    live.keyed.return_value = False
    assert controller.live_on_air("p/r1") is False
    controller._active = SimpleNamespace(ref=runs.RunRef("p", "r1", tmp_path), live=None)  # no live tail
    assert controller.live_on_air("p/r1") is False
