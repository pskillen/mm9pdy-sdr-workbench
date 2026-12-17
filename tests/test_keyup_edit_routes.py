import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.test_runs_api import authorize, make_client
from workbench.analysis import revs
from workbench.server.analysis_lane import EditSubmissionError


@pytest.fixture
def scene(tmp_path):
    with make_client(tmp_path) as client:
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        (ref.dir / "iq.u8").write_bytes(bytes(48000))
        store.update(ref, state="stopped", dongle={"sample_rate": 24000}, analysis={"current_rev": 1})
        revs.write_rev(ref.dir, 1, {"summary.json": {"keyups": []}}, provisional=False, upto_bytes=None)
        yield client, ref


def test_auth_and_validation(scene):
    client, ref = scene
    url = f"/api/runs/{ref.project}/{ref.id}/manual-keyups"
    assert client.post(url, json={"base_rev": 1, "t0": 0.1, "t1": 0.2}).status_code == 401
    authorize(client)
    lane = client.app.state.wb.analysis
    lane.submit_manual_edits = Mock(return_value=SimpleNamespace(provisional=False))
    for t0, t1 in ((0.2, 0.1), (0.1, 0.101), (0.1, 2)):
        assert client.post(url, json={"base_rev": 1, "t0": t0, "t1": t1}).status_code == 422
    assert client.post(url, json={"base_rev": 2, "t0": 0.1, "t1": 0.2}).status_code == 409
    added = client.post(url, json={"base_rev": 1, "t0": 0.1, "t1": 0.2})
    assert added.status_code == 202
    edits = lane.submit_manual_edits.call_args.kwargs["edits"]
    assert added.json()["manual"] == edits.manual[0].id
    store = client.app.state.wb.recording.store
    store.update(ref, keyup_edits=edits.model_dump(mode="json"))
    assert client.post(url, json={"base_rev": 1, "t0": 0.15, "t1": 0.25}).status_code == 422
    manual = url + "/" + edits.manual[0].id
    assert client.put(manual, json={"base_rev": 1, "t0": 0.3, "t1": 0.4}).status_code == 202
    assert client.request("DELETE", manual, json={"base_rev": 1}).status_code == 202
    assert not lane.submit_manual_edits.call_args.kwargs["edits"].manual
    assert client.request("DELETE", url + "/missing", json={"base_rev": 1}).status_code == 404


@pytest.mark.parametrize(
    ("reason", "status"), [("busy", 409), ("stale", 409), ("unfinished", 409), ("unavailable", 503)]
)
def test_choice_and_lane_errors(scene, reason, status):
    client, ref = scene
    authorize(client)
    path = ref.dir / "analysis" / "rev-1" / "summary.json"
    path.write_text(json.dumps({"keyups": [{"n": 1}]}))
    base = f"/api/runs/{ref.project}/{ref.id}"
    lane = client.app.state.wb.analysis
    lane.submit_keyup_choices = Mock(return_value=SimpleNamespace(provisional=False))
    options = client.get(base + "/revs/1/keyups/1/analysers").json()["analysers"]
    assert options
    url = base + "/keyups/1/analyse-as"
    for analyser in (options[0], options[-1], None):
        assert client.put(url, json={"base_rev": 1, "analyser": analyser}).status_code == 202
        assert lane.submit_keyup_choices.call_args.args[1].changes[0].analyser == analyser
    assert client.put(url, json={"base_rev": 1, "analyser": "unknown"}).status_code == 422
    assert client.put(base + "/keyups/99/analyse-as", json={"base_rev": 1, "analyser": None}).status_code == 404
    lane.submit_keyup_choices.side_effect = EditSubmissionError(reason, "Problem")
    response = client.put(url, json={"base_rev": 1, "analyser": None})
    assert (response.status_code, response.json()["reason"]) == (status, reason)


def test_edits_publish_through_real_worker(tmp_path):
    import time

    from tests.fsk4_helpers import build_run, lab_capture, load
    from workbench.analysis import worker

    with make_client(tmp_path) as client:
        authorize(client)
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        source = build_run(tmp_path, lab_capture("ideal"), name="source")
        record = json.loads((source / "run.json").read_text())
        (ref.dir / "iq.u8").write_bytes((source / "iq.u8").read_bytes())
        store.update(ref, state="stopped", **record)
        worker.analyse_run(ref.dir, 1)
        base = f"/api/runs/{ref.project}/{ref.id}"

        def wait(rev):
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if store.read(ref).get("analysis", {}).get(
                    "current_rev"
                ) == rev and not client.app.state.wb.analysis.is_busy(ref):
                    return
                time.sleep(0.05)
            pytest.fail(f"Revision {rev} did not publish")

        assert client.put(base + "/keyups/2/analyse-as", json={"base_rev": 1, "analyser": "m17"}).status_code == 202
        wait(2)
        assert load(ref.dir, "summary.json", 2)["keyups"][1]["analyse_as"]["analyser"] == "m17"
        chosen = next(row for row in load(ref.dir, "summary.json", 2)["keyups"] if row["n"] == 2)
        added = client.post(base + "/manual-keyups", json={"base_rev": 2, "t0": chosen["t0"], "t1": chosen["t1"]})
        assert added.status_code == 202
        wait(3)
        covered = load(ref.dir, "summary.json", 3)
        assert any(row.get("manual") == added.json()["manual"] for row in covered["keyups"])
        assert not any(row["n"] == 2 for row in covered["keyups"])
        assert covered["suppressed_keyups"] == [{"t0": chosen["t0"], "t1": chosen["t1"]}]
        assert any("Automatic key-up #2 overlaps manual key-up" in note for note in covered["keyup_notices"])

        manual_url = base + "/manual-keyups/" + added.json()["manual"]
        assert client.put(manual_url, json={"base_rev": 3, "t0": 0.11, "t1": 0.29}).status_code == 202
        wait(4)
        moved = load(ref.dir, "summary.json", 4)
        assert any(row["n"] == 2 for row in moved["keyups"])
        assert "suppressed_keyups" not in moved
        assert client.request("DELETE", manual_url, json={"base_rev": 4}).status_code == 202
        wait(5)
        assert not any(row.get("manual") for row in load(ref.dir, "summary.json", 5)["keyups"])
        assert client.put(base + "/keyups/2/analyse-as", json={"base_rev": 5, "analyser": "p25"}).status_code == 202
        wait(6)
        assert client.put(base + "/keyups/2/analyse-as", json={"base_rev": 6, "analyser": None}).status_code == 202
        wait(7)
        assert "analyse_as" not in next(row for row in load(ref.dir, "summary.json", 7)["keyups"] if row["n"] == 2)


def test_manual_route_accepts_covering_five_detections(scene):
    from workbench.analysis.keyup_edits import merge_keyups
    from workbench.analysis.stream import Detection, window_keyup

    client, ref = scene
    authorize(client)
    segments = [(0, 24000)]
    rows = [window_keyup(n, 0, start, start + 5, segments, 24000) for n, start in enumerate((10, 20, 30, 40, 50), 1)]
    raw = Detection(24000, 0, 10, 1, segments, rows, total_samples=24000)
    path = ref.dir / "analysis" / "rev-1" / "summary.json"
    path.write_text(json.dumps({"keyups": [{"n": row.n, "t0": row.t0, "t1": row.t1} for row in rows]}))
    lane = client.app.state.wb.analysis
    lane.submit_manual_edits = Mock(return_value=SimpleNamespace(provisional=False))
    url = f"/api/runs/{ref.project}/{ref.id}/manual-keyups"
    response = client.post(url, json={"base_rev": 1, "t0": 0.12, "t1": 0.55})
    assert response.status_code == 202
    edits = lane.submit_manual_edits.call_args.kwargs["edits"]
    merged = merge_keyups(raw, edits)
    assert [row.n for row in merged.detection.keyups] == [6]
    assert len(merged.notices) == 5
    assert all("restore automatic detection" in notice for notice in merged.notices)
    client.app.state.wb.recording.store.update(ref, keyup_edits=edits.model_dump(mode="json"))
    assert client.post(url, json={"base_rev": 1, "t0": 0.2, "t1": 0.3}).status_code == 422


def test_batch_validates_every_change_before_reserving_the_lane(scene):
    client, ref = scene
    path = ref.dir / "analysis" / "rev-1" / "summary.json"
    path.write_text(json.dumps({"keyups": [{"n": 1}, {"n": 3}]}))
    url = f"/api/runs/{ref.project}/{ref.id}/keyups/analyse-as"
    first = {"number": 1, "analyser": "fm"}
    clear = {"number": 3, "analyser": None}
    body = {"base_rev": 1, "changes": [first, clear]}
    assert client.put(url, json=body).status_code == 401
    assert client.get(url).status_code == 401
    authorize(client)
    status = client.get(url)
    assert status.json() == {"rev": 1, "busy": False} and status.headers["cache-control"] == "no-store"
    lane = client.app.state.wb.analysis
    lane.submit_keyup_choices = Mock(return_value=SimpleNamespace(provisional=False))
    for changes, status in [
        ([], 422),
        ([first, first], 422),
        ([first, {"number": 3}], 422),
        ([first, {"number": 3, "analyser": "missing"}], 422),
        ([first, {"number": 2, "analyser": None}], 404),
    ]:
        assert client.put(url, json={**body, "changes": changes}).status_code == status
    assert client.put(url, json={**body, "base_rev": 2}).status_code == 409
    lane.submit_keyup_choices.assert_not_called()
    assert client.put(url, json=body).status_code == 202
    lane.submit_keyup_choices.assert_called_once()
    assert lane.submit_keyup_choices.call_args.args[1].model_dump(mode="json")["changes"] == body["changes"]
