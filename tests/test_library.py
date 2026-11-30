import json
import time

import pytest

from tests.test_runs_api import authorize, make_client, wait_for_run


def add_run(
    client,
    *,
    label="",
    notes="",
    started="2026-11-18T13:19:41+00:00",
    frequency_hz=433_400_000,
    keyups=None,
    stopped=True,
    project="default",
    payload=1000,
):
    """A run folder made through the store: stopped (or still marked recording), with a payload file of known size."""
    store = client.app.state.wb.recording.store
    ref = store.create(project, "free", {})
    (ref.dir / "iq.u8").write_bytes(bytes(payload))
    store.update(ref, label=label, notes=notes, started=started, frequency_hz=frequency_hz)
    if stopped:
        store.finish(ref, None, payload)
    if keyups is not None:
        revision = ref.dir / "analysis" / "rev-1"
        revision.mkdir(parents=True)
        (revision / "summary.json").write_text(json.dumps({"rev": 1, "keyups": [{"n": n} for n in range(keyups)]}))
        store.update(ref, analysis={"current_rev": 1, "revs": [], "provisional": False})
    return ref


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        yield client


def test_library_routes_need_the_token(tmp_path):
    with make_client(tmp_path) as client:
        for method, path in (
            ("GET", "/api/runs"),
            ("GET", "/api/disk"),
            ("PATCH", "/api/runs/default/x"),
            ("DELETE", "/api/runs/default/x"),
            ("POST", "/api/runs/clear"),
        ):
            assert client.request(method, path, json={}).status_code == 401, (method, path)


def test_search_matches_label_notes_id_and_frequency_newest_first(client):
    old = add_run(client, label="Squelch test", notes="UV-5R Mini, antenna out", started="2026-11-18T10:00:00+00:00")
    new = add_run(client, label="Voice", notes="quiet", started="2026-11-19T10:00:00+00:00", frequency_hz=446_006_250)
    other = add_run(client, label="Elsewhere", project="other", started="2026-11-20T10:00:00+00:00")

    everything = client.get("/api/runs").json()
    assert [row["id"] for row in everything] == [other.id, new.id, old.id]
    assert [row["id"] for row in client.get("/api/runs?project=default").json()] == [new.id, old.id]
    assert [row["id"] for row in client.get("/api/runs", params={"q": "ANTENNA"}).json()] == [old.id]
    assert [row["id"] for row in client.get("/api/runs", params={"q": "squelch mini"}).json()] == [old.id]
    assert [row["id"] for row in client.get("/api/runs", params={"q": "446.006"}).json()] == [new.id]
    assert [row["id"] for row in client.get("/api/runs", params={"q": new.id}).json()] == [new.id]
    assert client.get("/api/runs", params={"q": "squelch voice"}).json() == []
    assert client.get("/api/runs?project=Not%20A%20Slug").status_code == 404


def test_a_row_carries_the_fields_later_phases_rely_on(client):
    ref = add_run(client, label="Voice", notes="n", keyups=2, payload=5000)
    (row,) = client.get("/api/runs").json()
    assert row | {"started": None} == {
        "project": "default",
        "id": ref.id,
        "kind": "free",
        "project_name": "default",
        "timeline": None,
        "label": "Voice",
        "notes": "n",
        "state": "stopped",
        "error": None,
        "started": None,
        "stopped": row["stopped"],
        "seconds": 0,
        "bytes": 5000,
        "disk_bytes": row["disk_bytes"],
        "frequency_hz": 433_400_000,
        "keyups": 2,
        "current_rev": 1,
        "provisional": False,
        "verdict": None,
    }
    assert row["disk_bytes"] >= 5000
    assert add_run(client).id != ref.id
    assert [r["keyups"] for r in client.get("/api/runs").json() if r["id"] != ref.id] == [None]


def test_a_guided_run_row_names_its_project_and_timeline(client):
    store = client.app.state.wb.recording.store
    ref = store.create("default", "timeline", {"timeline_id": "ab"})
    store.update(
        ref,
        timeline={"id": "ab", "name": "Mic gain A/B: two key-ups"},
        project_snapshot={"manifest": {"name": "Mic gain A/B"}},
    )
    row = next(r for r in client.get("/api/runs").json() if r["id"] == ref.id)
    assert row["kind"] == "timeline"
    assert row["project_name"] == "Mic gain A/B"
    assert row["timeline"] == {"id": "ab", "name": "Mic gain A/B: two key-ups"}


def test_a_guided_run_from_before_the_timeline_field_has_null_parts(client):
    store = client.app.state.wb.recording.store
    ref = store.create("default", "timeline", {"timeline_id": "ab"})
    row = next(r for r in client.get("/api/runs").json() if r["id"] == ref.id)
    assert row["timeline"] == {"id": None, "name": None}
    assert row["project_name"] == "default"


def test_label_and_notes_are_edited_and_persist(client):
    ref = add_run(client, label="Before")
    url = f"/api/runs/default/{ref.id}"
    response = client.patch(url, json={"label": "  After  ", "notes": "Heard it on the second try"})
    assert response.status_code == 200
    assert response.json()["label"] == "After"
    assert client.get("/api/runs").json()[0]["notes"] == "Heard it on the second try"
    assert json.loads((ref.dir / "run.json").read_text())["label"] == "After"
    assert client.patch(url, json={"notes": ""}).json()["label"] == "After"
    assert client.patch(url, json={"label": "x" * 201}).status_code == 422
    assert client.patch(url, json={"notes": "x" * 4001}).status_code == 422
    assert client.patch(url, json={"state": "recording"}).status_code == 422
    assert client.patch("/api/runs/default/missing", json={"label": "x"}).status_code == 404
    assert client.patch(url, json={"label": "x" * 200}).status_code == 200


def test_delete_needs_confirm_and_leaves_the_run_alone_without_it(client):
    ref = add_run(client, label="Keep me")
    url = f"/api/runs/default/{ref.id}"
    assert client.delete(url).status_code == 400
    assert client.request("DELETE", url, json={}).status_code == 400
    assert client.request("DELETE", url, json={"confirm": False}).status_code == 400
    assert client.request("DELETE", url, json={"confirm": "true"}).status_code == 400
    assert ref.dir.is_dir()
    response = client.request("DELETE", url, json={"confirm": True})
    assert response.status_code == 204
    assert not ref.dir.exists()
    assert client.get("/api/runs").json() == []
    assert client.request("DELETE", url, json={"confirm": True}).status_code == 404


def test_a_recording_run_cannot_be_deleted_or_cleared(client):
    ref = add_run(client, stopped=False)
    url = f"/api/runs/default/{ref.id}"
    refused = client.request("DELETE", url, json={"confirm": True})
    assert refused.status_code == 409
    assert "recording" in refused.json()["error"]
    assert client.post("/api/runs/clear", json={"confirm": "delete all"}).status_code == 409
    assert ref.dir.is_dir()


def test_the_run_being_recorded_now_is_refused_and_survives(client):
    ref = client.post("/api/runs", json={"label": "Live"}).json()
    wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] > 0)
    response = client.request("DELETE", f"/api/runs/{ref['project']}/{ref['id']}", json={"confirm": True})
    assert response.status_code == 409
    assert client.get("/api/runs/current").json()["id"] == ref["id"]
    assert client.post("/api/runs/current/stop").status_code == 204


def test_clear_needs_the_typed_phrase_and_can_be_scoped_to_a_project(client):
    first = add_run(client)
    second = add_run(client, project="other")
    assert client.post("/api/runs/clear", json={}).status_code == 400
    assert client.post("/api/runs/clear", json={"confirm": True}).status_code == 400
    assert client.post("/api/runs/clear", json={"confirm": "Delete all "}).status_code == 400
    assert client.post("/api/runs/clear").status_code == 400
    assert client.post("/api/runs/clear", json={"confirm": "delete all", "project": "../x"}).status_code == 404
    assert first.dir.is_dir() and second.dir.is_dir()

    assert client.post("/api/runs/clear", json={"confirm": "delete all", "project": "other"}).json() == {"removed": 1}
    assert first.dir.is_dir() and not second.dir.exists()
    assert client.post("/api/runs/clear", json={"confirm": "delete all"}).json() == {"removed": 1}
    assert client.get("/api/runs").json() == []


def test_deleting_the_last_run_leaves_no_dangling_current_run(client):
    kept = add_run(client, started="2026-11-18T10:00:00+00:00")
    last = add_run(client, started="2026-11-19T10:00:00+00:00")
    wb = client.app.state.wb
    wb.recording.startup()
    assert client.get("/api/runs/current").json()["id"] == last.id
    assert client.request("DELETE", f"/api/runs/default/{last.id}", json={"confirm": True}).status_code == 204
    assert client.get("/api/runs/current").json()["id"] == kept.id
    assert client.post("/api/runs/clear", json={"confirm": "delete all"}).status_code == 200
    assert client.get("/api/runs/current").json() is None


def test_disk_numbers_add_up(client):
    add_run(client, payload=4000)
    add_run(client, payload=2500)
    add_run(client, payload=700, project="other")
    runs = client.get("/api/runs").json()
    disk = client.get("/api/disk").json()
    assert set(disk) == {"cap", "used", "free", "volume_free", "by_project"}
    assert disk["used"] == sum(disk["by_project"].values()) == sum(row["disk_bytes"] for row in runs)
    assert disk["by_project"]["default"] == sum(row["disk_bytes"] for row in runs if row["project"] == "default")
    assert disk["cap"] == client.app.state.wb.cfg.disk_cap_bytes
    assert disk["free"] == disk["cap"] - disk["used"]
    assert disk["volume_free"] > 0


def test_paths_are_checked_and_links_are_never_followed(client, tmp_path):
    ref = add_run(client)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "run.json").write_text("{}")
    (ref.dir.parent / "linked").symlink_to(outside)
    assert [row["id"] for row in client.get("/api/runs").json()] == [ref.id]
    for path in ("/api/runs/default/linked", "/api/runs/default/..%2F..%2Fx", "/api/runs/Not%20a%20slug/x"):
        assert client.request("DELETE", path, json={"confirm": True}).status_code in (404, 405), path
        assert client.patch(path, json={"label": "x"}).status_code in (404, 405), path
    assert outside.is_dir() and (outside / "run.json").is_file()


def test_other_browsers_hear_about_a_change_through_a_library_notice(client):
    ref = add_run(client)
    hub = client.app.state.wb.hub
    seen = []
    original = hub.publish
    hub.publish = lambda kind, payload: (seen.append((kind, payload)), original(kind, payload))[1]
    client.patch(f"/api/runs/default/{ref.id}", json={"label": "Renamed"})
    client.request("DELETE", f"/api/runs/default/{ref.id}", json={"confirm": True})
    time.sleep(0.05)
    assert seen == [
        ("library", {"change": "edit", "runs": [f"default/{ref.id}"]}),
        ("library", {"change": "delete", "runs": [f"default/{ref.id}"]}),
    ]


def test_a_run_being_analysed_cannot_be_deleted(client, monkeypatch):
    ref = add_run(client)
    monkeypatch.setattr(client.app.state.wb.analysis, "is_busy", lambda busy: busy == ref)
    response = client.request("DELETE", f"/api/runs/default/{ref.id}", json={"confirm": True})
    assert response.status_code == 409
    assert "analysed" in response.json()["error"]
    assert client.post("/api/runs/clear", json={"confirm": "delete all"}).status_code == 409
    assert ref.dir.is_dir()


def test_a_run_queued_on_the_real_lane_is_refused_until_the_analysis_ends(client):
    ref = add_run(client, payload=240_000 * 2 * 2)
    lane = client.app.state.wb.analysis
    lane.request(ref)
    assert lane.is_busy(ref)
    refused = client.request("DELETE", f"/api/runs/default/{ref.id}", json={"confirm": True})
    assert refused.status_code == 409 and "analysed" in refused.json()["error"]
    deadline = time.monotonic() + 60
    while lane.is_busy(ref) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert client.request("DELETE", f"/api/runs/default/{ref.id}", json={"confirm": True}).status_code == 204
