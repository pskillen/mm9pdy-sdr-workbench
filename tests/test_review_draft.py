"""Results review previews and publication use the exact same detector windows."""

import json
import time

import numpy as np
import pytest

from tests.fsk4_helpers import load
from tests.test_runs_api import authorize, make_client
from workbench.analysis import review, worker
from workbench.sdk import synthetic

ID = "e" * 32
BASE = {"base_rev": 1, "draft_id": "a" * 32}
MARK = {"id": ID, "new": True, "t0": 0.02, "t1": 0.203, "analyser": "m17"}
SPLIT = {"gap_ms": 30, "minimum_ms": 50, "whole_capture": False, "threshold_db": 10}


@pytest.fixture
def scene(tmp_path):
    with make_client(tmp_path) as client:
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        # Two long tones, 40 ms apart. The project joins them, the proposed settings split them.
        iq = np.concatenate(
            [
                synthetic.tone_burst(0.4, 0.5, 0.02, 2000, 1000, amp=50, seed=4),
                synthetic.tone_burst(0.4, 0.02, 0.5, 2000, 1000, amp=50, seed=5),
            ]
        )
        iq.tofile(ref.dir / "iq.u8")
        store.update(
            ref,
            state="stopped",
            dongle={"sample_rate": 240000, "offset_hz": 50000},
            project_snapshot={
                "manifest": {"analysers": {"m17": {"mode": "off"}, "detector": {"options": {"hang_s": 1}}}}
            },
        )
        worker.analyse_run(ref.dir, 1)
        yield client, ref, f"/api/runs/{ref.project}/{ref.id}/keyups"


def wait(client, url, rev):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        status = client.get(url + "/analyse-as").json()
        if not status["busy"]:
            assert status["rev"] == rev
            return status
        time.sleep(0.05)
    pytest.fail("Analysis did not finish")


def test_preview_and_mixed_publication(scene, monkeypatch):
    client, ref, url = scene
    before = (ref.dir / "run.json").read_bytes()
    assert client.post(url + "/preview", json=BASE).status_code == 401
    assert client.put(url + "/edits", json=BASE).status_code == 401
    authorize(client)
    monkeypatch.setattr(review, "_scan", lambda *a: pytest.fail("Changing the gap must not re-read IQ"))
    (original,) = client.post(url + "/preview", json=BASE).json()["keyups"]
    assert original["base_number"] == 1
    body = {**BASE, "marks": [MARK], "detector": SPLIT}
    preview = client.post(url + "/preview", json=body).json()
    assert len(preview["keyups"]) == 3
    assert preview["keyups"][2]["base_number"] is None
    assert preview["keyups"][0] == {"t0": 0.02, "t1": 0.2, "manual": ID, "analyser": "m17"}
    assert preview["defaults"]["gap_ms"] == 1000
    assert (ref.dir / "run.json").read_bytes() == before
    body["detected"] = [{"span": preview["keyups"][2]["span"], "analyser": "am"}]
    assert client.put(url + "/edits", json=body).status_code == 202
    assert wait(client, url, 2)["draft_id"] == BASE["draft_id"]
    summary = load(ref.dir, "summary.json", 2)
    assert summary["detector"] == SPLIT
    assert [(k["t0"], k["t1"]) for k in summary["keyups"]] == [(k["t0"], k["t1"]) for k in preview["keyups"]]
    assert [k.get("analyse_as", {}).get("analyser") for k in summary["keyups"]] == ["m17", None, "am"]
    assert client.put(url + "/edits", json=body).status_code == 409
    assert client.post(url + "/preview", json=body).status_code == 409
    # A changed span and a choice on an existing detection go through one further revision.
    move = {
        **BASE,
        "base_rev": 2,
        "marks": [{"id": ID, "t0": 0.1, "t1": 0.25}],
        "changes": [{"number": 1, "analyser": "fm"}],
    }
    assert client.put(url + "/edits", json=move).status_code == 202
    wait(client, url, 3)
    updated = load(ref.dir, "summary.json", 3)
    assert updated["keyups"][0]["manual"] == ID
    assert [k["analyse_as"]["analyser"] for k in updated["keyups"]] == ["m17", "fm", "am"]
    assert updated["detector"] == SPLIT
    remove = {**BASE, "base_rev": 3, "remove": [ID], "detector": {**SPLIT, "threshold_db": 12}}
    monkeypatch.undo()
    assert client.put(url + "/edits", json=remove).status_code == 202
    wait(client, url, 4)
    assert client.post(url.removesuffix("keyups") + "analyse", json={}).status_code == 202
    wait(client, url, 5)
    final = load(ref.dir, "summary.json", 5)
    assert final["detector"]["threshold_db"] == 12
    assert len(final["keyups"]) == 2
    # A later explicit API threshold becomes the baseline for mixed edits, too.
    assert client.post(url.removesuffix("keyups") + "analyse", json={"threshold_db": 20}).status_code == 202
    wait(client, url, 6)
    add = {**BASE, "base_rev": 6, "marks": [MARK]}
    assert client.post(url + "/preview", json=add).json()["current"]["threshold_db"] == 20
    assert client.put(url + "/edits", json=add).status_code == 202
    wait(client, url, 7)
    assert load(ref.dir, "summary.json", 7)["detector"]["threshold_db"] == 20
    record = json.loads((ref.dir / "run.json").read_text())
    assert record["project_snapshot"]["manifest"]["analysers"]["detector"]["options"]["hang_s"] == 1


def test_invalid_edits_never_publish_and_old_runs_preview(scene):
    client, ref, url = scene
    authorize(client)
    for changes in [
        {},
        {"marks": [MARK, MARK]},
        {"marks": [MARK, {**MARK, "id": "f" * 32}]},
        {"marks": [{**MARK, "analyser": "missing"}]},
        {"detector": {**SPLIT, "gap_ms": 25}},
        {"detector": {**SPLIT, "minimum_ms": 0}},
        {"remove": [ID]},
        {"detected": [{"span": {"segment": 0, "start": 0, "stop": 1}, "analyser": "fm"}]},
    ]:
        assert client.put(url + "/edits", json={**BASE, **changes}).status_code == 422
    (ref.dir / "analysis/rev-1/hot.bin").unlink()
    for whole, count in [(False, 2), (True, 1), (False, 2)]:
        body = {**BASE, "detector": {**SPLIT, "whole_capture": whole}}
        assert len(client.post(url + "/preview", json=body).json()["keyups"]) == count
    assert client.get(url + "/analyse-as").json() == {"busy": False, "rev": 1}
