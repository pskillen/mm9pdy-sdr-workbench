"""A project's own analysers over HTTP: their results beside the built-ins', staleness, and their images."""

import json
import shutil

import pytest
from plugin_helpers import IQ, make_project, with_project
from test_runs_api import authorize, make_client

from workbench.analysis.worker import analyse_run

RUN = "20261122-120000-free"


@pytest.fixture
def served(tmp_path):
    """A client for a data dir holding one analysed run of a project with two plug-ins; also returns the project."""
    project = make_project(tmp_path / "project", {"ok_all": {}, "raise_on_2": {}, "capture_scope": {}})
    folder = tmp_path / "runs" / "default" / RUN
    folder.mkdir(parents=True)
    shutil.copyfile(IQ, folder / "iq.u8")
    record = {"dongle": {"sample_rate": 240_000, "offset_hz": 50_000}, "marks": []}
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    with_project(folder, project)
    analyse_run(folder, 1)
    with make_client(tmp_path) as client:
        authorize(client)
        yield client, project, f"/api/runs/default/{RUN}/revs/1"


def test_the_routes_need_the_token(served):
    client, _, base = served
    client.headers.pop("Authorization")
    for path in ("keyups/1", "plugins", "plugins/ok_all", "plugins/ok_all/k01/plot.png"):
        assert client.get(f"{base}/{path}").status_code == 401


def test_the_keyup_route_returns_plugin_results_beside_the_builtins(served):
    client, _, base = served
    response = client.get(f"{base}/keyups/1")
    results = response.json()["results"]
    assert {"levels", "fsk2", "ok_all", "raise_on_2"} <= set(results)
    plugin = results["ok_all"]
    assert plugin["status"] == "ok" and plugin["source"] == "plugin" and plugin["values"]["n"] == 1
    assert len(plugin["series"]) == 2 and plugin["density"], "the whole result comes back, not the light copy"
    assert response.headers["cache-control"] == "no-store", "staleness changes, so it is never cached"
    second = client.get(f"{base}/keyups/2").json()["results"]
    assert second["raise_on_2"]["status"] == "error" and "key-up two is bad" in second["raise_on_2"]["error"]
    assert second["ok_all"]["status"] == "ok", "one plug-in's failure hides nothing"
    # without plug-in results the revision is still cacheable
    assert "immutable" in client.get(f"{base}/capture").headers["cache-control"]


def test_a_changed_file_makes_the_result_stale_with_the_reason(served):
    client, project, base = served
    assert client.get(f"{base}/plugins").json()["plugins"]["ok_all"]["stale"] is None
    path = project / "analysers" / "ok_all.py"
    path.write_text(path.read_text() + "\n# edited\n", encoding="utf-8")
    plugin = client.get(f"{base}/keyups/1").json()["results"]["ok_all"]
    assert plugin["status"] == "stale" and plugin["stale"].startswith("file changed but VERSION was not bumped")
    assert plugin["values"]["n"] == 1, "the stored result is still readable"
    row = client.get(f"{base}/plugins").json()["plugins"]["ok_all"]
    assert row["stale"].startswith("file changed but VERSION was not bumped") and row["status"] == "ok"
    path.write_text(path.read_text().replace('"1.0.0"', '"2.0.0"'), encoding="utf-8")
    assert client.get(f"{base}/plugins").json()["plugins"]["ok_all"]["stale"].startswith("VERSION changed from 1.0.0")
    # a failed result keeps its own status
    broken = project / "analysers" / "raise_on_2.py"
    broken.write_text(broken.read_text() + "\n# edited\n", encoding="utf-8")
    assert client.get(f"{base}/keyups/2").json()["results"]["raise_on_2"]["status"] == "error"


def test_the_plugin_file_route_gives_every_keyup_or_the_whole_capture_result(served):
    client, _, base = served
    keyups = client.get(f"{base}/plugins/ok_all").json()["keyups"]
    assert set(keyups) == {"1", "2"} and keyups["1"]["series_file"] == "plugins/ok_all/k01.json"
    capture = client.get(f"{base}/plugins/capture_scope").json()["capture"]
    assert capture["scope"] == "capture" and capture["values"]["keyups"] == 2
    assert client.get(f"{base}/plugins/nothing").status_code == 404
    assert client.get(f"{base}/plugins/..%2Fsummary").status_code == 404
    assert client.get(f"{base}/plugins/Not_A_Name").status_code == 404


def test_an_image_is_served_as_a_picture_that_cannot_run_script(served):
    client, _, base = served
    response = client.get(f"{base}/plugins/ok_all/k01/plot.png")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'"
    for bad in (
        "plugins/ok_all/k01/..%2Fk02%2Fplot.png",
        "plugins/ok_all/k01/%2e%2e%2f%2e%2e%2fsummary.json",
        "plugins/ok_all/k01/plot.json",
        "plugins/ok_all/k1/plot.png",
        "plugins/ok_all/capture/plot.png",
        "plugins/..%2F..%2Fok_all/k01/plot.png",
        "plugins/ok_all/k01/nothing.png",
    ):
        assert client.get(f"{base}/{bad}").status_code == 404, bad


def test_an_image_that_is_a_symbolic_link_is_not_served(served, tmp_path):
    client, _, base = served
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"\x89PNG secret")
    link = tmp_path / "runs" / "default" / RUN / "analysis" / "rev-1" / "plugins" / "ok_all" / "k01" / "link.png"
    link.symlink_to(secret)
    assert client.get(f"{base}/plugins/ok_all/k01/link.png").status_code == 404
