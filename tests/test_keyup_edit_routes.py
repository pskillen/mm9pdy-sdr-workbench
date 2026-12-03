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
    lane.submit_keyup_choice = Mock(return_value=SimpleNamespace(provisional=False))
    options = client.get(base + "/revs/1/keyups/1/analysers").json()["analysers"]
    assert options
    url = base + "/keyups/1/analyse-as"
    for analyser in (options[0], options[-1], None):
        assert client.put(url, json={"base_rev": 1, "analyser": analyser}).status_code == 202
        assert lane.submit_keyup_choice.call_args.kwargs["analyser"] == analyser
    assert client.put(url, json={"base_rev": 1, "analyser": "unknown"}).status_code == 422
    assert client.put(base + "/keyups/99/analyse-as", json={"base_rev": 1, "analyser": None}).status_code == 404
    lane.submit_keyup_choice.side_effect = EditSubmissionError(reason, "Problem")
    assert client.put(url, json={"base_rev": 1, "analyser": None}).status_code == status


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
        added = client.post(base + "/manual-keyups", json={"base_rev": 2, "t0": 0.1, "t1": 0.3})
        assert added.status_code == 202
        wait(3)
        assert any(row.get("manual") == added.json()["manual"] for row in load(ref.dir, "summary.json", 3)["keyups"])

        manual_url = base + "/manual-keyups/" + added.json()["manual"]
        assert client.put(manual_url, json={"base_rev": 3, "t0": 0.11, "t1": 0.29}).status_code == 202
        wait(4)
        assert client.request("DELETE", manual_url, json={"base_rev": 4}).status_code == 202
        wait(5)
        assert not any(row.get("manual") for row in load(ref.dir, "summary.json", 5)["keyups"])
        assert client.put(base + "/keyups/2/analyse-as", json={"base_rev": 5, "analyser": "p25"}).status_code == 202
        wait(6)
        assert client.put(base + "/keyups/2/analyse-as", json={"base_rev": 6, "analyser": None}).status_code == 202
        wait(7)
        assert "analyse_as" not in next(row for row in load(ref.dir, "summary.json", 7)["keyups"] if row["n"] == 2)
