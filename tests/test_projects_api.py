import json
import time

from tests.project_helpers import BROKEN, DM32, UV5R, copy_project, edit_manifest
from tests.test_results_api import _poll
from tests.test_runs_api import authorize, make_client, wait_for_run
from workbench.project import load_project

WS = "ws://127.0.0.1:49152/api/ws"


def _current(client):
    return next(row["id"] for row in client.get("/api/projects").json() if row["current"])


def test_a_real_server_lists_only_default_and_leaves_the_id_demo_free(tmp_path):
    from fastapi.testclient import TestClient

    from workbench.config import Config
    from workbench.server.app import create_app

    mine = copy_project(UV5R, tmp_path / "mine")
    edit_manifest(mine, lambda m: m.update(id="demo", name="My own demo"))
    app = create_app(Config(data_dir=tmp_path / "data", projects=[mine]), demo=False)
    with TestClient(app, base_url="http://127.0.0.1:49152") as client:
        authorize(client)
        rows = client.get("/api/projects").json()
        assert [(row["id"], row["builtin"]) for row in rows] == [("default", True), ("demo", False)]
        assert rows[1]["name"] == "My own demo" and rows[1]["selectable"] and not rows[1]["errors"]
    plain = create_app(Config(data_dir=tmp_path / "plain"), demo=False)
    with TestClient(plain, base_url="http://127.0.0.1:49152") as client:
        authorize(client)
        assert [row["id"] for row in client.get("/api/projects").json()] == ["default"]


def test_every_project_route_needs_the_token(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/projects/default").status_code == 401
        assert client.post("/api/projects/current", json={"id": "default"}).status_code == 401


def test_list_has_the_built_in_default_and_every_registered_project(tmp_path):
    with make_client(tmp_path, projects=[UV5R, DM32, BROKEN]) as client:
        authorize(client)
        rows = {row["id"]: row for row in client.get("/api/projects").json()}
        assert list(rows) == ["default", "demo", "uv5r-mini-messaging", "dm32-m17-rx", "broken-demo"]
        assert rows["default"] | {"warnings": [], "errors": []} == {
            "id": "default",
            "name": "Default project",
            "path": rows["default"]["path"],
            "builtin": True,
            "current": True,
            "selectable": True,
            "valid": True,
            "read_only": False,
            "reason": None,
            "errors": [],
            "warnings": [],
            "last_used": None,
            "run_count": 0,
        }
        assert rows["uv5r-mini-messaging"]["valid"] and rows["uv5r-mini-messaging"]["path"] == str(UV5R.resolve())
        assert rows["dm32-m17-rx"]["valid"] and len(rows["dm32-m17-rx"]["warnings"]) == 1
        broken = rows["broken-demo"]
        assert not broken["valid"] and not broken["selectable"] and broken["errors"]
        assert broken["reason"] and broken["path"] == str(BROKEN.resolve())


def test_detail_has_everything_a_project_view_needs(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        body = client.get("/api/projects/uv5r-mini-messaging").json()
        assert body["manifest"]["id"] == "uv5r-mini-messaging" and body["manifest"]["tests"][0]["pass"]
        assert [step["id"] for step in body["timelines"]["bench2"]["steps"]][:3] == ["ra", "kv", "v1"]
        [analyser] = body["analysers"]
        assert analyser["name"] == "fsk_frame_timing" and analyser["version"] == "1.0.0"
        assert analyser["sidecar_text"].startswith("# fsk_frame_timing")
        python_tests = [test for test in body["tests"] if test["kind"] == "python"]
        assert [test["id"] for test in python_tests] == ["seq-increments", "rx-matches-air"]
        assert python_tests[0]["sidecar_text"].startswith("# seq-increments")
        assert body["tests"][0]["sidecar_text"] is None
        assert body["actions"] == {} and body["decode_profiles"] == ["decode-profiles/bk4819-2fsk@2.json"]
        assert body["readme"].startswith("# UV-5R Mini")  # raw Markdown, P4b renders it
        assert body["valid"] and body["errors"] == [] and body["warnings"] == []
        assert body["changed_on_disk"] is False and len(body["content_hash"]) == 64
    with make_client(tmp_path / "other", projects=[DM32]) as client:
        authorize(client)
        body = client.get("/api/projects/dm32-m17-rx").json()
        assert body["actions"]["rx-chain"]["results"]["name"] == "rx_chain"
        assert body["valid"] and [item["where"] for item in body["warnings"]] == [
            "project.json: dongle.gain_db",
        ]


def test_unknown_or_malformed_ids_are_404(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        assert client.get("/api/projects/nope").status_code == 404
        assert client.get("/api/projects/Not%20A%20Slug").status_code == 404
        assert client.get("/api/projects/..%2F..%2Fetc").status_code == 404
        assert client.post("/api/projects/current", json={"id": "nope"}).status_code == 404
        assert client.post("/api/projects/current", json={}).status_code == 422


def test_selecting_a_project_updates_state_defaults_and_survives_a_restart(tmp_path):
    cfg = {"projects": [UV5R, DM32]}
    with make_client(tmp_path, **cfg) as client:
        authorize(client)
        with client.websocket_connect(WS, headers={"Authorization": client.headers["Authorization"]}) as ws:
            state = ws.receive_json()["state"]["project"]["value"]
            assert state["id"] == "default" and state["markers"][0] == {"key": "1", "label": "Voice (marker)"}
            assert state["firmware"] is None and state["changed_on_disk"] is False and state["read_only"] is False
            chosen = client.post("/api/projects/current", json={"id": "dm32-m17-rx"})
            assert chosen.status_code == 200 and chosen.json()["id"] == "dm32-m17-rx"
            deadline = time.monotonic() + 5
            while True:
                assert time.monotonic() < deadline, "the chosen project never reached the socket"
                update = ws.receive_json()["state"]
                project = update.get("project") or {}
                if project.get("value", {}).get("id") == "dm32-m17-rx":
                    break
            value = project["value"]
            assert value["name"] == "DM32 M17 RX" and value["firmware"]["expects"] == "7c4f06c"
            assert value["frequencies"][0] == {
                "id": "hotspot",
                "label": "Hotspot TX (DIG 438.8)",
                "hz": 438800000,
                "bandwidth_hz": 12500,
            }
            assert value["markers"] == []
        defaults = client.get("/api/dongle/defaults").json()
        assert defaults == {
            "frequency_hz": 438_800_000.0,
            "gain": "auto",
            "digital_agc": False,
            "ppm": 0,
            "sample_rate": 240_000,
            "offset_hz": 60_000,
        }
        assert client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"}).status_code == 200
        assert client.get("/api/dongle/defaults").json()["frequency_hz"] == 433_400_000.0
        assert client.get("/api/dongle/defaults").json()["offset_hz"] == 50_000  # the config's, the project gives none
        assert _current(client) == "uv5r-mini-messaging"
    with make_client(tmp_path, **cfg) as client:  # the choice is kept
        authorize(client)
        assert _current(client) == "uv5r-mini-messaging"


def test_the_default_project_keeps_the_configured_frequency(tmp_path):
    with make_client(tmp_path, default_frequency_hz=145_500_000.0) as client:
        authorize(client)
        assert client.get("/api/dongle/defaults").json()["frequency_hz"] == 145_500_000.0


def test_an_unloadable_project_cannot_be_selected(tmp_path):
    with make_client(tmp_path, projects=[BROKEN]) as client:
        authorize(client)
        response = client.post("/api/projects/current", json={"id": "broken-demo"})
        assert response.status_code == 409
        assert "cannot be opened" in response.json()["error"] and "validate" in response.json()["error"]
        assert client.get("/api/projects").json()[0]["current"] is True


def test_a_second_project_with_the_same_id_is_flagged(tmp_path):
    twin = copy_project(UV5R, tmp_path / "twin")
    with make_client(tmp_path / "data", projects=[UV5R, twin]) as client:
        authorize(client)
        rows = client.get("/api/projects").json()
        assert [row["id"] for row in rows] == ["default", "demo", "uv5r-mini-messaging", "twin"]
        by_id = {row["id"]: row for row in rows}
        assert by_id["uv5r-mini-messaging"]["selectable"] and not by_id["twin"]["selectable"]
        assert "already uses the id" in by_id["twin"]["errors"][0]["message"]


def test_a_run_starts_under_the_current_project_with_a_snapshot(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        ref = client.post("/api/runs", json={"label": "Under a project"}).json()
        assert ref["project"] == "uv5r-mini-messaging"
        folder = tmp_path / "runs" / "uv5r-mini-messaging" / ref["id"]
        record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        project = load_project(UV5R)
        assert record["project"] == "uv5r-mini-messaging" and record["frequency_hz"] == 433_400_000.0
        assert record["firmware"] == {
            "name": "uv5rmini-mod",
            "expects": "0.9.2-rc.1",
            "commit": "a1b2c3d",
            "note": "msg_fsk",
        }
        assert record["project_hash"] == project.content_hash
        snap = record["project_snapshot"]
        assert snap["manifest"]["id"] == "uv5r-mini-messaging" and snap["path"] == str(UV5R.resolve())
        assert snap["timelines"]["bench2"]["steps"][0]["id"] == "ra"
        assert snap["files"] == project.files and snap["content_hash"] == project.content_hash
        assert all(len(digest) == 64 for digest in snap["files"].values())
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] > 0)
        marker = client.post("/api/runs/current/markers", json={"key": "2", "nonce": "n2"}).json()
        assert marker["label"] == "Armed send"  # the project's own marker labels
        client.post("/api/runs/current/stop")


def test_a_run_uses_the_projects_dongle_block(tmp_path):
    with make_client(tmp_path, projects=[DM32]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "dm32-m17-rx"})
        client.post("/api/runs", json={})
        run = wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] > 0)
        assert run["frequency_hz"] == 438_800_000.0 and run["tune_hz"] == 438_740_000
        assert run["dongle"] == {
            "gain": "auto",
            "digital_agc": False,
            "ppm": 0,
            "sample_rate": 240_000,
            "offset_hz": 60_000,
        }
        client.post("/api/runs/current/stop")


def test_editing_the_project_mid_run_changes_nothing_for_that_run(tmp_path):
    folder = copy_project(UV5R, tmp_path / "mine")
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        with client.websocket_connect(WS, headers={"Authorization": client.headers["Authorization"]}) as ws:
            assert ws.receive_json()["state"]["project"]["value"]["changed_on_disk"] is False
            ref = client.post("/api/runs", json={}).json()
            run_json = tmp_path / "data" / "runs" / ref["project"] / ref["id"] / "run.json"
            before = json.loads(run_json.read_text(encoding="utf-8"))["project_snapshot"]

            edit_manifest(folder, lambda m: m.update(description="edited while recording"))
            assert client.get("/api/projects/uv5r-mini-messaging").json()["changed_on_disk"] is True
            assert _current(client) == "uv5r-mini-messaging"
            while True:  # an earlier project update (from the start) may still be queued ahead of it
                message = ws.receive()
                if message.get("text") is None:
                    continue  # a waterfall row
                update = json.loads(message["text"]).get("state", {})
                if "project" in update and update["project"]["value"]["changed_on_disk"]:
                    break

            after = json.loads(run_json.read_text(encoding="utf-8"))["project_snapshot"]
            assert after == before and "edited" not in after["manifest"]["description"]
            wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] > 0)
            client.post("/api/runs/current/stop")

            second = client.post("/api/runs", json={}).json()  # the next run picks the edit up
            record = json.loads(
                (tmp_path / "data" / "runs" / second["project"] / second["id"] / "run.json").read_text(encoding="utf-8")
            )
            assert record["project_snapshot"]["manifest"]["description"] == "edited while recording"
            assert record["project_hash"] != before["content_hash"]
            assert client.get("/api/projects/uv5r-mini-messaging").json()["changed_on_disk"] is False
            client.post("/api/runs/current/stop")


def test_the_change_check_runs_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr("workbench.server.projects.CHECK_SECONDS", 0.05)
    folder = copy_project(UV5R, tmp_path / "mine")
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        with client.websocket_connect(WS, headers={"Authorization": client.headers["Authorization"]}) as ws:
            ws.receive_json()
            (folder / "analysers" / "fsk_frame_timing.md").write_text("changed\n", encoding="utf-8")
            deadline = time.monotonic() + 5
            seen = None
            while time.monotonic() < deadline and not seen:
                update = ws.receive_json().get("state", {})
                seen = update.get("project", {}).get("value", {}).get("changed_on_disk")
            assert seen is True
            (folder / "README.md").write_text("not a block file\n", encoding="utf-8")


def test_a_read_only_project_opens_but_will_not_start(tmp_path):
    folder = copy_project(UV5R, tmp_path / "old")
    edit_manifest(folder, lambda m: m.update(workbench=">=9,<10"))
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        listed = next(row for row in client.get("/api/projects").json() if row["id"] == "uv5r-mini-messaging")
        assert listed["read_only"] is True and listed["selectable"] is True
        assert listed["reason"].startswith("made for workbench >=9,<10, this is ")
        assert client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"}).json()["read_only"] is True
        refused = client.post("/api/runs", json={})
        assert refused.status_code == 409
        assert refused.json()["error"].startswith(
            "This project is read-only: it was made for workbench >=9,<10, this is "
        )
        assert not (tmp_path / "data" / "runs" / "uv5r-mini-messaging").exists()
        client.post("/api/projects/current", json={"id": "default"})
        assert client.post("/api/runs", json={}).status_code == 200
        client.post("/api/runs/current/stop")


def test_a_project_cannot_be_switched_while_recording(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        client.post("/api/runs", json={})
        refused = client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        assert refused.status_code == 409 and "Stop the current run" in refused.json()["error"]
        client.post("/api/runs/current/stop")
        assert client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"}).status_code == 200


def test_a_project_that_stopped_loading_refuses_to_start_a_run(tmp_path):
    folder = copy_project(UV5R, tmp_path / "mine")
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        (folder / "project.json").write_text("{", encoding="utf-8")
        refused = client.post("/api/runs", json={})
        assert refused.status_code == 409 and "cannot be loaded now" in refused.json()["error"]
        assert client.get("/api/projects/uv5r-mini-messaging").json()["changed_on_disk"] is True


def _decode_profiles(client, ref):
    summary = client.get(f"/api/runs/{ref['project']}/{ref['id']}/revs/1/summary").json()
    return {row["decode"]["profile"] for row in summary["keyups"] if row["decode"]}


def test_the_profile_of_the_project_resolves_for_its_runs(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        ref = client.post("/api/runs", json={}).json()  # the default project: the built-in @1
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 2 * 240_000)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        assert _decode_profiles(client, ref) == {"bk4819-2fsk@1"}

        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        ref = client.post("/api/runs", json={}).json()  # @2 exists only in the project's own decode-profiles/
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 2 * 240_000)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        assert _decode_profiles(client, ref) == {"bk4819-2fsk@2"}


def test_a_project_decodes_with_its_own_profile_and_levels_options(tmp_path, make_run):
    from workbench.analysis.worker import _project_settings, analyse_run
    from workbench.project import snapshot
    from workbench.sdk import synthetic

    folder = copy_project(UV5R, tmp_path / "mine")
    edit_manifest(
        folder, lambda m: m["analysers"].update(levels={"options": {"silent_rms_hz": 5000, "bandwidth_hz": 20000}})
    )
    snap = snapshot(load_project(folder))
    profiles, project_dir, options = _project_settings({"project_snapshot": snap, "frequency_hz": 433_400_000.0})
    assert profiles == ("bk4819-2fsk@2",) and project_dir == folder.resolve()
    assert options == {"bandwidth_hz": 20000.0, "silent_rms_hz": 5000.0}
    assert _project_settings({}) == (("bk4819-2fsk@1",), None, {})
    assert _project_settings({"project_snapshot": {**snap, "path": str(tmp_path / "gone")}})[1] is None

    run = make_run(synthetic.fsk_burst(44, 3, 1200, pad=0.4, seed=4))
    record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    (run / "run.json").write_text(json.dumps({**record, "project_snapshot": snap, "frequency_hz": 433_400_000.0}))
    analyse_run(run, 1)
    summary = json.loads((run / "analysis" / "rev-1" / "summary.json").read_text(encoding="utf-8"))
    [keyup] = summary["keyups"]
    assert keyup["decode"]["profile"] == "bk4819-2fsk@2" and keyup["decode"]["crc_ok"] is True
    assert keyup["values"]["silent"] is True  # 5000 Hz RMS is the project's own silent threshold
    levels = json.loads((run / "analysis" / "rev-1" / "levels.json").read_text(encoding="utf-8"))
    assert levels["keyups"]["1"]["status"] == "ok"
