"""Refresh projects: the server reads the registered project folders again without a restart."""

import json

from fastapi.testclient import TestClient

from tests.project_helpers import DM32, UV5R, copy_project
from tests.test_runs_api import authorize
from workbench.config import load_config
from workbench.server.app import create_app


def _current(client):
    return next(row["id"] for row in client.get("/api/projects").json() if row["current"])


def _client_from_config(tmp_path, folders, *, demo=False):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"projects": [str(folder) for folder in folders]}), encoding="utf-8")
    app = create_app(load_config(config, data=tmp_path / "data"), demo=demo)
    return config, TestClient(app, base_url="http://127.0.0.1:49152")


def test_refresh_picks_up_a_project_added_after_the_server_started(tmp_path):
    config, client = _client_from_config(tmp_path, [UV5R])
    with client:
        authorize(client)
        assert [row["id"] for row in client.get("/api/projects").json()] == ["default", "uv5r-mini-messaging"]
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        config.write_text(json.dumps({"projects": [str(UV5R), str(DM32)]}), encoding="utf-8")
        assert [row["id"] for row in client.get("/api/projects").json()] == ["default", "uv5r-mini-messaging"]
        response = client.post("/api/projects/rescan")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()] == ["default", "uv5r-mini-messaging", "dm32-m17-rx"]
        assert _current(client) == "uv5r-mini-messaging"  # the current project stays selected
        assert [row["id"] for row in client.get("/api/projects").json()][-1] == "dm32-m17-rx"


def test_refresh_shows_a_project_that_now_fails_with_its_errors_and_does_not_crash(tmp_path):
    mine = copy_project(UV5R, tmp_path / "mine")
    _config, client = _client_from_config(tmp_path, [mine])
    with client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        (mine / "project.json").write_text("{ not json", encoding="utf-8")
        rows = {row["id"]: row for row in client.post("/api/projects/rescan").json()}
        assert rows["uv5r-mini-messaging"]["selectable"] is False and rows["uv5r-mini-messaging"]["errors"]
        assert rows["uv5r-mini-messaging"]["current"] is True
        assert _current(client) == "uv5r-mini-messaging"


def test_refresh_during_a_run_is_refused_when_it_would_drop_the_runs_project(tmp_path):
    # demo=True: this test starts a run, and without the demo recorder that run records from a real RTL-SDR.
    config, client = _client_from_config(tmp_path, [UV5R], demo=True)
    with client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        assert client.post("/api/runs", json={}).status_code == 200
        config.write_text(json.dumps({"projects": [str(DM32)]}), encoding="utf-8")
        refused = client.post("/api/projects/rescan")
        assert refused.status_code == 409 and "Stop the current run" in refused.json()["error"]
        assert _current(client) == "uv5r-mini-messaging"
        config.write_text(json.dumps({"projects": [str(UV5R), str(DM32)]}), encoding="utf-8")
        assert client.post("/api/projects/rescan").status_code == 200  # adding is fine mid-run
        client.post("/api/runs/current/stop")


def test_refresh_when_idle_falls_back_to_default_if_the_current_project_was_removed(tmp_path):
    config, client = _client_from_config(tmp_path, [UV5R, DM32])
    with client:
        authorize(client)
        client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"})
        config.write_text(json.dumps({"projects": [str(DM32)]}), encoding="utf-8")
        rows = client.post("/api/projects/rescan").json()
        assert [row["id"] for row in rows if row["current"]] == ["default"]
        assert _current(client) == "default"


def test_refresh_needs_the_token_and_reports_a_broken_config(tmp_path):
    config, client = _client_from_config(tmp_path, [UV5R])
    with client:
        assert client.post("/api/projects/rescan").status_code == 401
        authorize(client)
        config.write_text("{ nope", encoding="utf-8")
        broken = client.post("/api/projects/rescan")
        assert broken.status_code == 409 and "config" in broken.json()["error"]


def test_add_and_remove_tell_a_running_server_to_refresh(tmp_path, capsys, monkeypatch):
    from tests.test_cli_projects import run

    monkeypatch.setattr("workbench.cli.live_address", lambda data_dir: ("127.0.0.1", 9000))
    assert run(tmp_path, "projects", "add", str(UV5R)) == 0
    assert "Refresh projects" in capsys.readouterr().out
    assert run(tmp_path, "projects", "remove", "uv5r-mini-messaging") == 0
    assert "Refresh projects" in capsys.readouterr().out
    monkeypatch.setattr("workbench.cli.live_address", lambda data_dir: None)
    assert run(tmp_path, "projects", "add", str(UV5R)) == 0
    assert "Refresh projects" not in capsys.readouterr().out
