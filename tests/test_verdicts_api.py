"""The verdict routes: a run's computed verdict, the owner's override, a tests-only pass, and what the files carry."""

import csv
import json
import shutil
import time

import pytest
from plugin_helpers import IQ
from project_helpers import UV5R, copy_project

from tests.test_runs_api import authorize, make_client
from workbench.project.loader import load_project, snapshot


def seed_run(client, folder):
    """A finished run of the UV-5R fixture capture under a copy of the UV-5R project (voice tags), not yet analysed."""
    store = client.app.state.wb.recording.store
    ref = store.create("default", "free", {})
    shutil.copyfile(IQ, ref.dir / "iq.u8")
    project = copy_project(UV5R, folder / "proj")
    shutil.rmtree(project / "analysers")  # the example's own analyser is not what this is about
    manifest = json.loads((project / "project.json").read_text())
    manifest["analysers"] = {}
    (project / "project.json").write_text(json.dumps(manifest))
    store.update(
        ref,
        dongle={"sample_rate": 240_000, "offset_hz": 50_000},
        frequency_hz=433_400_000.0,
        project_snapshot=snapshot(load_project(project)),
        tags_timeline=[{"t": None, "wall": 1, "tags": {"kind": "voice", "radio": "A"}, "source": "x#1"}],
    )
    store.finish(ref, None, (ref.dir / "iq.u8").stat().st_size)
    return ref


def wait_for_rev(client, ref, rev, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = client.app.state.wb.recording.store.read(ref).get("analysis", {}).get("current_rev")
        if found == rev:
            return
        time.sleep(0.1)
    pytest.fail(f"Timed out waiting for revision {rev}")


@pytest.fixture
def analysed(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        ref = seed_run(client, tmp_path)
        assert client.post(f"/api/runs/default/{ref.id}/analyse", json={}).status_code == 202
        wait_for_rev(client, ref, 1)
        yield client, ref


def test_the_routes_need_the_token(tmp_path):
    with make_client(tmp_path) as client:
        for method, path in (
            ("GET", "/api/runs/default/x/verdict"),
            ("POST", "/api/runs/default/x/verdict"),
            ("DELETE", "/api/runs/default/x/verdict"),
            ("POST", "/api/runs/default/x/retest"),
            ("GET", "/api/runs/default/x/revs/1/tests"),
            ("GET", "/api/runs/default/x/revs/1/table"),
        ):
            assert client.request(method, path, json={}).status_code == 401, (method, path)


def test_the_computed_verdict_comes_from_the_worst_keyup_and_reaches_the_library_and_run_json(analysed):
    client, ref = analysed
    found = client.get(f"/api/runs/default/{ref.id}/verdict").json()
    assert found["status"] == "fail" and found["set_by_you"] is False and found["override"] is None
    assert found["computed"]["source"] == "voice-has-audio" and found["computed"]["keyup"] == 2
    assert found["counts"] == {"pass": 1, "warn": 0, "fail": 1, "unrated": 0}
    assert found["errors"] == {"analysers": 0, "tests": 0, "items": []}
    record = client.app.state.wb.recording.store.read(ref)
    assert record["verdict"]["computed"]["status"] == "fail"
    [row] = client.get("/api/runs").json()
    assert row["verdict"] == {
        "status": "fail",
        "source": "voice-has-audio",
        "reason": found["computed"]["reason"],
        "set_by_you": False,
    }
    tests = client.get(f"/api/runs/default/{ref.id}/revs/1/tests").json()
    assert tests["keyups"]["2"]["verdict"]["verdict"] == "fail"
    summary = client.get(f"/api/runs/default/{ref.id}/revs/1/summary").json()
    assert [k["verdict"]["status"] for k in summary["keyups"]] == ["pass", "fail"]


def test_the_table_of_a_revision_is_served_with_its_totals(analysed):
    client, ref = analysed
    found = client.get(f"/api/runs/default/{ref.id}/revs/1/table").json()
    assert (
        found["rev"] == 1 and found["totals"]["cells"]["on_air"] == 2 and found["totals"]["cells"]["verdict"] == "fail"
    )
    assert client.get(f"/api/runs/default/{ref.id}/revs/9/table").status_code == 404
    assert "sent,on_air" in client.get(f"/api/runs/default/{ref.id}/export/table.csv").text


def test_an_override_is_kept_beside_the_computed_verdict_and_survives_a_new_analysis(analysed):
    client, ref = analysed
    base = f"/api/runs/default/{ref.id}"
    for bad in (
        {"status": "great"},
        {"status": "pass", "note": "x" * 3000},
        {},
        {"status": "unrated"},
        {"status": "pass"},
        {"status": "pass", "note": ""},
        {"status": "pass", "note": "   "},
    ):
        assert client.post(f"{base}/verdict", json=bad).status_code == 422, bad
    set_ = client.post(f"{base}/verdict", json={"status": "pass", "note": "Antenna was unplugged", "device": "Phone"})
    assert set_.status_code == 200
    body = set_.json()
    assert body["status"] == "pass" and body["set_by_you"] is True
    assert body["override"]["note"] == "Antenna was unplugged" and body["override"]["device"] == "Phone"
    assert body["override"]["at"].endswith("+00:00")
    assert body["computed"]["status"] == "fail"  # the computed one is never changed
    [row] = client.get("/api/runs").json()
    assert row["verdict"]["status"] == "pass" and row["verdict"]["set_by_you"] is True
    assert row["verdict"]["source"] == "you" and row["verdict"]["reason"] == "Antenna was unplugged"

    assert client.post(f"{base}/analyse", json={}).status_code == 202
    wait_for_rev(client, ref, 2)
    again = client.get(f"{base}/verdict").json()
    assert again["status"] == "pass" and again["set_by_you"] is True and again["computed"]["status"] == "fail"

    cleared = client.delete(f"{base}/verdict").json()
    assert cleared["override"] is None and cleared["status"] == "fail" and cleared["set_by_you"] is False
    assert "override" not in client.app.state.wb.recording.store.read(ref)["verdict"]


def test_the_export_carries_every_vote_and_the_run_verdict_and_follows_an_override(analysed):
    client, ref = analysed
    base = f"/api/runs/default/{ref.id}"
    results = json.loads((ref.dir / "export" / "results.json").read_text())
    assert results["verdict"]["status"] == "fail" and results["verdict"]["set_by_you"] is False
    assert results["verdict"]["counts"] == {"pass": 1, "warn": 0, "fail": 1, "unrated": 0}
    dead = results["keyups"][1]
    assert dead["verdict"]["status"] == "fail" and dead["verdict"]["source"] == "voice-has-audio"
    assert {vote["source"] for vote in dead["votes"]} == {"voice-has-audio", "on-frequency"}
    assert next(v for v in dead["votes"] if v["source"] == "voice-has-audio")["verdict"] == "fail"
    rows = list(csv.DictReader((ref.dir / "export" / "keyups.csv").open()))
    assert [r["verdict"] for r in rows] == ["pass", "fail"]
    assert "rms_dev_audio_hz = 2.23" in rows[1]["verdict_reason"]

    client.post(f"{base}/verdict", json={"status": "warn", "note": "Judged by ear"})
    results = json.loads((ref.dir / "export" / "results.json").read_text())
    assert results["verdict"]["status"] == "warn" and results["verdict"]["override"]["note"] == "Judged by ear"
    assert results["verdict"]["computed"]["status"] == "fail"
    client.delete(f"{base}/verdict")
    assert json.loads((ref.dir / "export" / "results.json").read_text())["verdict"]["set_by_you"] is False


def test_retest_makes_a_new_revision_with_the_same_analyser_results(analysed):
    client, ref = analysed
    base = f"/api/runs/default/{ref.id}"
    before = (ref.dir / "analysis" / "rev-1" / "levels.json").read_bytes()
    assert client.post(f"{base}/retest").status_code == 202
    wait_for_rev(client, ref, 2)
    assert (ref.dir / "analysis" / "rev-2" / "levels.json").read_bytes() == before
    assert client.get(f"{base}/revs/2/tests").json()["run"]["computed"]["status"] == "fail"
    assert client.get(f"{base}/verdict").json()["rev"] == 2


def test_retest_needs_an_analysed_run_and_verdict_routes_404_for_unknown_runs(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        ref = client.app.state.wb.recording.store.create("default", "free", {})
        assert client.post(f"/api/runs/default/{ref.id}/retest").status_code == 409
        assert client.get("/api/runs/default/nothing/verdict").status_code == 404
        assert client.post("/api/runs/default/nothing/verdict", json={"status": "pass"}).status_code == 404
        assert client.delete("/api/runs/default/nothing/verdict").status_code == 404
        assert client.get("/api/runs/default/..%2Fx/verdict").status_code == 404


def test_an_aborted_run_shows_aborted_as_its_computed_verdict_and_the_override_still_works(analysed):
    client, ref = analysed
    base = f"/api/runs/default/{ref.id}"
    client.app.state.wb.recording.store.modify(ref, lambda r: r.update(verdict={**r["verdict"], "aborted": "Stopped"}))
    found = client.get(f"{base}/verdict").json()
    assert found["computed"]["status"] == "aborted" and found["computed"]["reason"] == "Stopped"
    assert found["status"] == "aborted"
    assert client.get("/api/runs").json()[0]["verdict"]["status"] == "aborted"
    over = client.post(f"{base}/verdict", json={"status": "pass", "note": "Fine"}).json()
    assert over["status"] == "pass" and over["computed"]["status"] == "aborted" and over["set_by_you"] is True


def test_the_lane_never_lets_a_tests_only_request_replace_a_waiting_full_analysis(tmp_path):
    with make_client(tmp_path) as client:
        lane = client.app.state.wb.analysis
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        (ref.dir / "iq.u8").write_bytes(bytes(100))
        lane._closed = False
        lane.shutdown()  # stop the worker thread so queued jobs stay queued
        lane._closed = False
        full = lane.request(ref)
        assert lane.retest(ref) is full  # the full analysis runs the tests too
        assert [job.tests_only for job in lane._queue] == [False]
        lane._queue.clear()
        first = lane.retest(ref)
        assert first.tests_only is True and first.provisional is False and first.upto_bytes is None
        replaced = lane.request(ref)  # a full request replaces a waiting retest
        assert [job.tests_only for job in lane._queue] == [False] and replaced is lane._queue[0]


def test_a_missing_or_blank_note_is_refused_in_plain_words(analysed):
    client, ref = analysed
    for note in ("", "   \n"):
        found = client.post(f"/api/runs/default/{ref.id}/verdict", json={"status": "pass", "note": note})
        assert found.status_code == 422 and found.json() == {"error": "Say why: an override needs a note"}
    assert client.get(f"/api/runs/default/{ref.id}/verdict").json()["override"] is None


def test_an_override_survives_a_tests_only_pass(analysed):
    client, ref = analysed
    base = f"/api/runs/default/{ref.id}"
    client.post(f"{base}/verdict", json={"status": "warn", "note": "By ear"})
    assert client.post(f"{base}/retest").status_code == 202
    wait_for_rev(client, ref, 2)
    found = client.get(f"{base}/verdict").json()
    assert found["status"] == "warn" and found["set_by_you"] is True and found["computed"]["status"] == "fail"
    assert json.loads((ref.dir / "export" / "results.json").read_text())["verdict"]["override"]["note"] == "By ear"
