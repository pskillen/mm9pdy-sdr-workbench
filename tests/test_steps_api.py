import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import pytest
from run_helpers import make_project, prompt
from test_runs_api import authorize, make_client, wait_for_run

STEPS = [
    {"id": "ra", "block": "set-tags", "text": "Radio A", "tags": {"radio": "A"}},
    {"id": "kv", "block": "set-tags", "text": "Voice", "silent": True, "tags": {"kind": "voice"}},
    prompt("go"),
    prompt("keyup", expect={"keyups": 1}),
    {"id": "wait", "block": "timer", "text": "Wait", "seconds": 1},
    {"id": "pick", "block": "set-tags", "text": "Who", "choose": {"radio": ["A", "B"]}},
    {
        "id": "ask",
        "block": "input",
        "text": "What did B show?",
        "bind": "latest-keyup",
        "fields": [{"name": "rx", "type": "choice", "options": ["Good", "Bad"]}, {"name": "note", "type": "text"}],
    },
    {"id": "an", "block": "analyse", "text": "Analyse"},
]
WINDOW = {"from": "go", "to": "end", "stop_after_s": 0, "max_s": 60}


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as client:
        yield client


@pytest.fixture
def rig(tmp_path):
    folder = tmp_path / "rig"
    make_project(folder, STEPS, recording=WINDOW)
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        assert client.post("/api/projects/current", json={"id": "rig"}).status_code == 200
        yield client


def start(client, **extra):
    response = client.post("/api/runs", json={"timeline": "t", **extra})
    assert response.status_code == 200, response.text
    return response.json()


def active(client):
    return client.get("/api/runs/current/steps").json()


def uid_of(client):
    state = active(client)
    return next(step["uid"] for step in state["steps"] if step["status"] == "active")


def wait_for(check, what, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    pytest.fail(f"Timed out waiting for {what}")


def wait_run(client, ready, what="the run to be ready"):
    return wait_for(lambda: (run := client.get("/api/runs/current").json()) and ready(run) and run, what)


def wait_keyup(client):
    return wait_for(lambda: client.get("/api/runs/current/live-keyups").json(), "a live key-up")


def step(client, uid, verb, body=None):
    return client.post(f"/api/runs/current/steps/{quote(uid)}/{verb}", json=body or {})


def test_every_step_route_needs_the_token(rig):
    anonymous = make_client(Path(rig.app.state.wb.cfg.data_dir) / "anon")
    with anonymous:
        for method, path in (
            ("get", "/api/runs/current/steps"),
            ("post", "/api/runs/current/steps/a%231/next"),
            ("post", "/api/runs/current/abort"),
            ("post", "/api/runs/default/x/keyups/restore"),
        ):
            assert getattr(anonymous, method)(path).status_code == 401


def test_walk_a_timeline_with_bearer_auth_and_see_tags_and_input_in_the_results(rig, tmp_path):
    ref = start(rig)
    folder = tmp_path / "data" / "runs" / ref["project"] / ref["id"]
    assert ref["id"].endswith("-t") and (folder / "run.json").is_file()
    run = rig.get("/api/runs/current").json()
    assert run["kind"] == "timeline" and run["timeline"]["id"] == "t" and run["state"] == "recording"
    assert [s["status"] for s in run["steps"]][:3] == ["active", "pending", "pending"]
    # Starting waits for `armed`, and the window stays shut until `go` becomes active: nothing written yet.
    assert run["rec"]["state"] == "armed"
    assert run["rec"]["samples"] == 0 and run["rec"]["first_buffer_unix"] is None

    # Tags A; the silent step applies kind=voice, and `go`, the from step, opens the window as it becomes active.
    # The recorder leaves `armed` on its next buffer (68 ms), so wait for samples rather than look for `armed`.
    assert step(rig, "ra#1", "next").status_code == 200
    assert uid_of(rig) == "go#1"
    wait_run(rig, lambda run: run["rec"] and run["rec"]["samples"] > 0)

    assert step(rig, "go#1", "next").status_code == 200
    assert uid_of(rig) == "keyup#1"
    wait_keyup(rig)
    assert step(rig, "keyup#1", "next").status_code == 200
    early = step(rig, "wait#1", "next")  # the countdown has not started
    assert early.status_code == 409
    held = step(rig, "wait#1", "hold")  # this timer does not move on by itself
    assert held.status_code == 409 and held.json()["error"] == "This step does not move on by itself"
    assert step(rig, "wait#1", "start-timer").status_code == 200
    assert step(rig, "wait#1", "next").status_code == 409
    time.sleep(1.1)
    assert step(rig, "wait#1", "next").status_code == 200
    assert step(rig, "pick#1", "choose", {"radio": "Z"}).status_code == 400
    assert step(rig, "pick#1", "choose", {"radio": "B"}).status_code == 200
    bad = step(rig, "ask#1", "input", {"values": {"rx": "Maybe"}})
    assert bad.status_code == 400 and "rx" in bad.json()["fields"]
    latest = rig.get("/api/runs/current/live-keyups").json()[-1]
    assert step(rig, "ask#1", "input", {"values": {"rx": "Good", "note": "clear"}}).status_code == 200

    state = wait_for(lambda: (s := active(rig))["state"] == "ended" and s, "the run to end")
    assert state["ended"] == {"kind": "completed"}
    assert [s["status"] for s in state["steps"]] == ["done"] * 8
    wait_run(rig, lambda run: run["state"] == "stopped")
    done = wait_run(rig, lambda run: run.get("analysis") and not run["analysis"]["provisional"], "the final analysis")
    rev = done["analysis"]["current_rev"]
    summary = json.loads((folder / "analysis" / f"rev-{rev}" / "summary.json").read_text())
    first = summary["keyups"][0]
    assert first["tags"] == {"radio": "A", "kind": "voice"}  # the tags in force when it started, not "B"
    assert first["step"] in ("go#1", "keyup#1") and first["superseded"] is False
    assert latest["tags"] == {"radio": "A", "kind": "voice"} and latest["step"]  # live key-ups carry them too
    middle = (latest["t0"] + latest["t1"]) / 2
    owner = next(k for k in summary["keyups"] if k["t0"] <= middle <= k["t1"])  # numbering may differ from live
    assert owner["input"] == {"rx": "Good", "note": "clear"}
    assert [k["n"] for k in summary["keyups"] if k["input"]] == [owner["n"]]
    export = json.loads((folder / "export" / "results.json").read_text())
    assert export["keyups"][0]["tags"] == {"radio": "A", "kind": "voice"}
    header = (folder / "export" / "keyups.csv").read_text().splitlines()[0].split(",")
    assert {"step", "superseded", "tag_radio", "tag_kind", "input_rx", "input_note"} <= set(header)


def test_two_browsers_pressing_next_together_advance_once(rig):
    start(rig)
    assert step(rig, "ra#1", "next").status_code == 200
    assert uid_of(rig) == "go#1"
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: step(rig, "go#1", "next").status_code, range(8)))
    assert sorted(codes) == [200] + [409] * 7
    assert uid_of(rig) == "keyup#1"  # one step on, not two
    assert step(rig, "go#1", "next").status_code == 409  # the page that missed it is told so


def test_abort_needs_a_reason_stops_recording_and_leaves_analyse_working(rig, tmp_path):
    ref = start(rig)
    folder = tmp_path / "data" / "runs" / ref["project"] / ref["id"]
    step(rig, "ra#1", "next")
    step(rig, "go#1", "next")
    wait_run(rig, lambda run: run["rec"] and run["rec"]["samples"] > 16000)
    blank = rig.post("/api/runs/current/abort", json={"reason": " "})
    assert blank.status_code == 400 and "reason" in blank.json()["fields"]
    aborted = rig.post("/api/runs/current/abort", json={"reason": "Radio fell off the bench"})
    assert aborted.status_code == 200 and aborted.json()["ended"]["kind"] == "aborted"
    run = wait_run(rig, lambda run: run["state"] == "stopped")
    assert run["verdict"]["aborted"] == "Radio fell off the bench"
    assert [s["status"] for s in run["steps"]][:5] == ["done", "done", "done", "aborted", "pending"]
    assert rig.post("/api/runs/current/abort", json={"reason": "again"}).status_code == 409
    assert step(rig, "keyup#1", "next").status_code == 409
    wait_run(rig, lambda run: run.get("analysis"), "the automatic analysis")
    assert rig.post("/api/runs/current/analyse", json={}).status_code == 202  # Analyse stays available
    assert (folder / "iq.u8").stat().st_size > 0


def test_stop_on_a_timeline_run_is_an_abort_in_the_owners_words(rig):
    start(rig)
    assert rig.post("/api/runs/current/stop").status_code == 204
    run = wait_run(rig, lambda run: run["state"] in ("stopped", "error"))
    assert run["verdict"]["aborted"] == "Stopped by the owner"
    assert run["bytes"] == 0 and run["kind"] == "timeline"  # a run that never recorded keeps its record


def test_a_bad_request_to_start_leaves_things_as_they_were(rig, tmp_path):
    assert rig.post("/api/runs", json={"timeline": "nope"}).status_code == 404
    assert rig.post("/api/runs", json={"timeline": "Bad Id"}).status_code == 422
    assert not (tmp_path / "data" / "runs" / "rig").exists()


def test_a_busy_dongle_fails_the_start_and_leaves_no_run_folder(rig, tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_DEMO_FAIL", "busy")
    response = rig.post("/api/runs", json={"timeline": "t"})
    assert response.status_code == 409 and "Dongle busy" in response.json()["error"]
    runs = tmp_path / "data" / "runs" / "rig"
    assert not runs.exists()
    assert rig.get("/api/runs/current/steps").json() == {"run": None, "steps": []}


def test_a_free_run_is_unchanged_and_has_no_steps(client):
    authorize(client)
    ref = client.post("/api/runs", json={"label": "free"}).json()
    run = wait_for_run(client, lambda run: run and run["rec"] and run["rec"]["samples"] > 0)
    assert run["kind"] == "free" and "steps" not in run
    assert client.get("/api/runs/current/steps").json()["steps"] == []
    assert client.post("/api/runs/current/steps/a%231/next").status_code == 409
    client.post("/api/runs/current/stop")
    assert ref["id"].endswith("-free")


def test_the_run_state_part_follows_the_engine_on_the_socket(rig):
    with rig.websocket_connect(
        "ws://127.0.0.1:49152/api/ws", headers={"Authorization": rig.headers["Authorization"]}
    ) as ws:
        assert ws.receive_json()["state"]["run"]["value"] is None
        start(rig)
        seen = None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            message = ws.receive_json()
            seen = message.get("state", {}).get("run", seen)
            if seen and seen["value"] and seen["value"]["current"]:
                break
        assert seen["value"]["current"]["uid"] == "ra#1" and seen["value"]["total"] == 8
        step(rig, "ra#1", "next")


@pytest.fixture
def arm(tmp_path):
    iq = tmp_path / "iq.u8"
    argv = [sys.executable, "-I", "-m", "workbench.recorder", "--source", "demo", "--freq", "433350000"]
    argv += ["--rate", "240000", "--gain", "auto", "--ppm", "0", "--dagc", "off", "--max-samples", "2400000", "--armed"]
    process = subprocess.Popen([*argv, str(iq)], stderr=subprocess.PIPE, env=dict(os.environ))
    yield process, iq
    if process.poll() is None:
        process.kill()
    process.wait()
    process.stderr.close()


def test_an_armed_recorder_writes_nothing_until_it_is_signalled(arm):
    process, iq = arm
    meta = iq.with_name("rec.json")
    wait_for(lambda: meta.is_file() and json.loads(meta.read_text())["state"] == "armed", "armed")
    time.sleep(0.5)  # plenty of buffers have gone by
    assert iq.stat().st_size == 0
    state = json.loads(meta.read_text())
    assert state["samples"] == 0 and state["first_buffer_unix"] is None

    process.send_signal(signal.SIGUSR1)
    wait_for(lambda: iq.stat().st_size > 0, "samples after the signal")
    time.sleep(0.3)
    kept = json.loads(meta.read_text())
    assert kept["first_buffer_unix"] is not None and kept["samples"] > 0
    process.send_signal(signal.SIGTERM)  # SIGTERM still stops it
    assert process.wait(timeout=5) == 0
    assert json.loads(meta.read_text())["state"] == "stopped"


def test_an_armed_recorder_that_is_stopped_before_the_signal_keeps_nothing(arm):
    process, iq = arm
    meta = iq.with_name("rec.json")
    wait_for(lambda: meta.is_file(), "armed")
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=5) == 0
    assert iq.stat().st_size == 0


def test_waiting_for_the_dongle_does_not_hold_the_recording_lock(rig, monkeypatch):
    from workbench.server.recording import RecordingController

    real = RecordingController._await_armed

    def slow(self, active):
        time.sleep(1.5)
        return real(self, active)

    monkeypatch.setattr(RecordingController, "_await_armed", slow)
    with ThreadPoolExecutor(1) as pool:
        starting = pool.submit(lambda: rig.post("/api/runs", json={"timeline": "t"}))
        time.sleep(0.4)
        began = time.monotonic()
        assert rig.get("/api/runs/current").status_code == 200  # a state read does not wait for the dongle
        assert rig.post("/api/runs", json={}).status_code == 409  # and a second start is told one is going
        assert time.monotonic() - began < 1.0
        assert starting.result().status_code == 200


def test_a_screen_log_is_typed_up_to_8000_characters_and_keeps_its_lines():
    from workbench.project.schema import Input
    from workbench.run.steps import StepError, clean_values

    field = {"name": "log", "type": "screen-log", "screen": "d890-list@1"}
    step = Input.model_validate({"id": "i", "block": "input", "text": "x", "bind": "run", "fields": [field]})
    assert clean_values(step, {"log": "x" * 8000}) == {"log": "x" * 8000}
    with pytest.raises(StepError) as error:
        clean_values(step, {"log": "x" * 8001})
    assert error.value.fields == {"log": "Enter a log of at most 8000 characters"}
    assert clean_values(step, {"log": "1 a  \r\n2 b\n\n3 c   "}) == {"log": "1 a\n2 b\n\n3 c"}
    with pytest.raises(StepError):
        clean_values(step, {"log": "   "})
    with pytest.raises(StepError):
        clean_values(step, {"log": 5})


def test_hold_keeps_an_auto_advance_timer_on_screen(tmp_path):
    folder = tmp_path / "rig"
    wait = {"id": "wait", "block": "timer", "text": "Wait", "seconds": 1, "auto_start": True, "auto_advance": True}
    make_project(folder, [wait, prompt("after")], recording=WINDOW | {"from": "start"})
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        assert client.post("/api/projects/current", json={"id": "rig"}).status_code == 200
        start(client)
        assert step(client, "wait#1", "hold").status_code == 200
        assert step(client, "wait#1", "hold").status_code == 409
        time.sleep(1.3)  # past zero: the engine's ticker would have moved an unheld timer on
        state = client.get("/api/runs/current/steps").json()
        first = state["steps"][0]
        assert (first["uid"], first["status"], first.get("advance_held")) == ("wait#1", "active", "owner")
        assert step(client, "wait#1", "next").status_code == 200
        client.post("/api/runs/current/abort", json={"reason": "done"})
