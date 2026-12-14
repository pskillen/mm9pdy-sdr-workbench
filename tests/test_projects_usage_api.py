from tests.project_helpers import UV5R
from tests.test_runs_api import authorize, make_client


def test_usage_fields_follow_project_switches(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        rows = {row["id"]: row for row in client.get("/api/projects").json()}
        assert rows["uv5r-mini-messaging"]["last_used"] is None
        assert rows["uv5r-mini-messaging"]["run_count"] == 0
        assert client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"}).status_code == 200
        rows = {row["id"]: row for row in client.get("/api/projects").json()}
        assert rows["uv5r-mini-messaging"]["last_used"]
        assert rows["uv5r-mini-messaging"]["run_count"] == 0


def test_starting_a_run_updates_usage_and_count(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        response = client.post("/api/runs", json={})
        assert response.status_code == 200
        rows = {row["id"]: row for row in client.get("/api/projects").json()}
        assert rows["default"]["last_used"]
        assert rows["default"]["run_count"] == 1
        client.post("/api/runs/current/stop")
