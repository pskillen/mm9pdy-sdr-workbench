"""The routes behind an action's results card: the revision's `external` records and the files they name."""

import json
import os

import pytest
from fake_png import PNG

from tests.test_runs_api import authorize, make_client

SECRET = "the capture and run.json are never served through the files route"


@pytest.fixture
def served(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        (ref.dir / "rx_chain" / "A1-80").mkdir(parents=True)
        (ref.dir / "rx_chain" / "A1-80" / "hf.png").write_bytes(PNG)
        (ref.dir / "rx_chain" / "notes.txt").write_text("hello\n", encoding="utf-8")
        (ref.dir / "rx_chain" / "plot.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8"
        )
        (ref.dir / "unlisted.txt").write_text(SECRET, encoding="utf-8")
        outside = tmp_path / "outside.txt"
        outside.write_text(SECRET, encoding="utf-8")
        (ref.dir / "rx_chain" / "link.txt").symlink_to(outside)
        os.link(outside, ref.dir / "rx_chain" / "hard.txt")  # a second name for a file outside the run
        os.mkfifo(ref.dir / "rx_chain" / "pipe.txt")
        (ref.dir / "rx_chain" / "stale.txt").write_text("hello\n", encoding="utf-8")
        folder = ref.dir / "analysis" / "rev-1" / "external"
        folder.mkdir(parents=True)
        record = {
            "name": "rx_chain",
            "status": "ok",
            "source": "action",
            "files": [
                {"path": "rx_chain/A1-80/hf.png", "kind": "image", "size": len(PNG)},
                {"path": "rx_chain/notes.txt", "kind": "file", "size": 6},
                {"path": "rx_chain/plot.svg", "kind": "image", "size": 46},
                {"path": "rx_chain/link.txt", "kind": "file", "size": 1},
                {"path": "rx_chain/hard.txt", "kind": "file", "size": 1},
                {"path": "rx_chain/pipe.txt", "kind": "file", "size": 0},
                {"path": "rx_chain/stale.txt", "kind": "file", "size": 6, "mtime_ns": 1},
                {"path": "run.json", "kind": "file", "size": 1},  # a record that was tampered with
                {"path": "../outside.txt", "kind": "file", "size": 1},
            ],
        }
        (folder / "rx_chain.json").write_text(json.dumps(record), encoding="utf-8")
        (ref.dir / "analysis" / "rev-1" / "meta.json").write_text("{}", encoding="utf-8")
        store.modify(ref, lambda r: r.update(analysis={"current_rev": 1}))
        yield client, f"/api/runs/{ref.project}/{ref.id}"


def test_the_routes_need_the_token(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/api/runs/current/revs/1/external").status_code == 401
        assert client.get("/api/runs/current/files", params={"path": "x"}).status_code == 401


def test_the_revisions_external_records_come_back_by_name(served):
    client, base = served
    found = client.get(f"{base}/revs/1/external")
    assert found.status_code == 200 and list(found.json()) == ["rx_chain"]
    assert found.headers["cache-control"].startswith("private, max-age=")
    assert client.get(f"{base}/revs/2/external").status_code == 404


def test_a_picture_is_served_as_an_image_that_can_run_nothing(served):
    client, base = served
    got = client.get(f"{base}/files", params={"path": "rx_chain/A1-80/hf.png", "rev": 1})
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png"
    assert got.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'"
    svg = client.get(f"{base}/files", params={"path": "rx_chain/plot.svg"})  # the current revision by default
    assert (
        svg.headers["content-type"] == "image/svg+xml"
        and "default-src 'none'" in svg.headers["content-security-policy"]
    )


def test_another_file_is_a_download(served):
    client, base = served
    got = client.get(f"{base}/files", params={"path": "rx_chain/notes.txt"})
    assert got.status_code == 200 and got.text == "hello\n"
    assert got.headers["content-type"] == "application/octet-stream"
    assert 'attachment; filename="notes.txt"' in got.headers["content-disposition"]


@pytest.mark.parametrize(
    "path",
    [
        "unlisted.txt",  # inside the run, but no result named it
        "run.json",  # named by a tampered record, still the run's own record
        "iq.u8",
        "../outside.txt",
        "rx_chain/../unlisted.txt",
        "/etc/hostname",
        "rx_chain/link.txt",  # a symbolic link out of the run
        "rx_chain/hard.txt",  # a hard link to a file outside it
        "rx_chain/pipe.txt",  # a pipe: opening it must not block
        "rx_chain/missing.png",
        "rx_chain",
        "",
    ],
)
def test_a_file_the_revision_did_not_name_or_that_leaves_the_run_is_refused(served, path):
    client, base = served
    got = client.get(f"{base}/files", params={"path": path})
    assert got.status_code in (404, 422), path
    assert SECRET not in got.text


def test_a_revision_that_is_not_there_has_no_files(served):
    client, base = served
    assert client.get(f"{base}/files", params={"path": "rx_chain/notes.txt", "rev": 9}).status_code == 404


def test_a_file_rewritten_after_the_revision_was_made_is_not_shown_as_its_own(served):
    client, base = served
    got = client.get(f"{base}/files", params={"path": "rx_chain/stale.txt"})
    assert got.status_code == 410 and "changed after this revision" in got.json()["error"]
