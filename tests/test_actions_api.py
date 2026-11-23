"""Check and action steps through the HTTP and WebSocket API, in a demo server."""

import json
import sys
import time
from pathlib import Path
from threading import Thread
from urllib.parse import quote

import pytest
from run_helpers import make_project, prompt
from test_runs_api import authorize, make_client

from workbench.server.action_lane import Job

BIN = Path(__file__).parent / "fixtures" / "bin"
PY = sys.executable
WS = "ws://127.0.0.1:49152/api/ws"
SECRET = "ultra-secret-7731"
ACTIONS = {
    "probe": {"kind": "check", "argv": [PY, "-c", "import sys; print('probe says no'); sys.exit(1)"]},
    "send": {
        "kind": "action",
        "env": ["LAB_SRC"],
        "argv": [PY, str(BIN / "printenv.py"), "LAB_SRC", "{radio}"],
    },
    "slow": {"kind": "action", "argv": [PY, str(BIN / "lines.py"), "200", "0.05"]},
}
STEPS = [
    {"id": "pick", "block": "set-tags", "text": "Pick", "choose": {"radio": ["A", "B"]}},
    {"id": "c", "block": "check", "text": "Link is up", "action": "probe"},
    {"id": "s", "block": "action", "text": "Send", "action": "send", "confirm": "Ready?", "cue_s": 2},
    {"id": "w", "block": "action", "text": "Wait", "action": "slow"},
    prompt("end"),
]


def step(client, uid, verb, body=None):
    return client.post(f"/api/runs/current/steps/{quote(uid)}/{verb}", json=body or {})


def wait_for(check, what, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    pytest.fail(f"Timed out waiting for {what}")


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_SRC", SECRET)
    folder = tmp_path / "rig"
    make_project(folder, STEPS, manifest={"actions": ACTIONS})
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        assert client.post("/api/projects/current", json={"id": "rig"}).status_code == 200
        yield client


def current(client):
    """The run state as a browser sees it: from a fresh WebSocket hello."""
    with client.websocket_connect(WS, headers={"Authorization": client.headers["Authorization"]}) as ws:
        return ws.receive_json()["state"]["run"]["value"]


def test_the_routes_need_the_token_and_name_only_a_step(rig):
    rig.post("/api/runs", json={"timeline": "t"}).raise_for_status()
    anonymous = make_client(Path(rig.app.state.wb.cfg.data_dir) / "anon")
    with anonymous:
        for method, path in (
            ("post", "/api/runs/current/steps/c%231/go"),
            ("post", "/api/runs/current/steps/c%231/override"),
            ("post", "/api/runs/current/steps/c%231/stop"),
            ("get", "/api/runs/current/steps/c%231/output"),
        ):
            assert getattr(anonymous, method)(path).status_code == 401
    # No argv or command in a body is ever read: an extra key is ignored, and a bad verb is not a route.
    assert step(rig, "pick#1", "run", {"argv": ["id"]}).status_code == 422
    assert step(rig, "pick#1", "go", {"argv": ["id"]}).status_code == 409


def test_a_secret_never_reaches_an_api_response_a_websocket_message_a_log_or_the_run_json(rig, tmp_path):
    seen: list = []
    bodies: list = []

    def pump(ws):
        try:
            while True:
                message = ws.receive()
                if message.get("text"):  # the waterfall's binary frames are not messages
                    seen.append(json.loads(message["text"]))
        except Exception:  # noqa: BLE001 - the socket closed
            return

    started = rig.post("/api/runs", json={"timeline": "t"})
    bodies.append(started.text)
    ref = started.json()
    with rig.websocket_connect(WS, headers={"Authorization": rig.headers["Authorization"]}) as ws:
        reader = Thread(target=pump, args=(ws,), daemon=True)
        reader.start()
        bodies.append(step(rig, "pick#1", "choose", {"radio": "A"}).text)
        wait_for(lambda: current(rig)["current"]["action"]["status"] == "failed", "the check to fail")
        assert current(rig)["current"]["action"]["exit"] == 1
        output = rig.get("/api/runs/current/steps/c%231/output")
        assert output.json()["lines"] == ["probe says no"] and output.json()["exit"] == 1
        override = step(rig, "c#1", "override", {"device": "Phone", "note": "probe is flaky"})
        assert override.status_code == 200, override.text
        bodies.append(override.text)

        shown = current(rig)["current"]
        assert shown["uid"] == "s#1" and shown["action"]["status"] == "waiting" and shown["cue_s"] == 2
        assert shown["action"]["env"] == [{"name": "LAB_SRC", "set": True}]
        assert shown["action"]["argv"][-1] == "A"
        go = step(rig, "s#1", "go")
        assert go.status_code == 200
        bodies.append(go.text)
        wait_for(lambda: current(rig)["current"]["step_id"] == "w", "the send to finish")
        output = rig.get("/api/runs/current/steps/s%231/output")
        bodies.append(output.text)
        assert output.json()["lines"][:2] == ["LAB_SRC=***", "A=<unset>"]
        bodies.append(rig.get("/api/runs/current/steps").text)
        wait_for(
            lambda: any(m.get("type") == "job" and m.get("step") == "s#1" and "exit" in m for m in seen), "the exit"
        )
        step(rig, "w#1", "stop")
    reader.join(5)

    jobs = [m for m in seen if m.get("type") == "job" and m.get("step") == "s#1"]
    assert next(line for m in jobs for line in m["lines"]) == "LAB_SRC=***"
    assert jobs[-1]["exit"] == 0 and jobs[0]["lane"] == "action"
    folder = Path(rig.app.state.wb.cfg.data_dir) / "runs" / ref["project"] / ref["id"]
    files = [(folder / "run.json").read_text(encoding="utf-8")]
    files += [path.read_text(encoding="utf-8") for path in (folder / "actions").iterdir()]
    everything = json.dumps(seen) + "".join(bodies) + "".join(files)
    assert SECRET not in everything
    assert any(
        m.get("state", {}).get("jobs", {}).get("value", {}).get("action") for m in seen if m.get("type") == "state"
    )


def test_a_second_command_is_refused_with_409_and_its_words(rig, tmp_path):
    rig.post("/api/runs", json={"timeline": "t"}).raise_for_status()
    wb = rig.app.state.wb
    step(rig, "pick#1", "choose", {"radio": "B"})
    wait_for(lambda: current(rig)["current"]["action"]["status"] == "failed", "the check")
    step(rig, "c#1", "override", {"note": "ok"})
    done: list = []
    wb.actions.start(
        Job(
            "other#1",
            "x/y",
            [PY, str(BIN / "lines.py"), "100", "0.05"],
            tmp_path,
            {},
            [],
            30,
            tmp_path / "o.log",
            done.append,
        )
    )
    refused = step(rig, "s#1", "go")
    assert refused.status_code == 409
    assert "Another command is still running" in refused.json()["error"] and "stale" not in refused.json()
    wb.actions.cancel()
    wait_for(lambda: wb.actions.running() is None, "the lane to be free")
    assert step(rig, "s#1", "go").status_code == 200


def test_a_press_for_a_step_that_moved_on_is_marked_stale(rig):
    rig.post("/api/runs", json={"timeline": "t"}).raise_for_status()
    stale = step(rig, "c#1", "override", {"note": "ok"})
    assert stale.status_code == 409 and stale.json()["stale"] is True
    assert rig.get("/api/runs/current/steps/pick%231/output").status_code == 404


def test_stopping_a_running_action_over_the_api_marks_the_step_failed(rig):
    rig.post("/api/runs", json={"timeline": "t"}).raise_for_status()
    step(rig, "pick#1", "choose", {"radio": "A"})
    wait_for(lambda: current(rig)["current"]["action"]["status"] == "failed", "the check")
    step(rig, "c#1", "override", {"note": "ok"})
    step(rig, "s#1", "go")
    wait_for(lambda: current(rig)["current"]["step_id"] == "w", "the send")
    wait_for(lambda: current(rig)["current"]["action"]["status"] == "running", "the slow action")
    assert step(rig, "w#1", "skip").status_code == 409
    assert step(rig, "w#1", "stop").status_code == 200
    shown = wait_for(lambda: (c := current(rig)["current"])["status"] == "failed" and c, "the step to fail")
    assert shown["action"]["message"] == "stopped by you"
    assert step(rig, "w#1", "redo").status_code == 200
