"""Shots over HTTP: uploading photos of a radio's screen for a `screen-log` step, the shared draft and its guards."""

import json
import stat
from urllib.parse import quote

import pytest
from run_helpers import make_project, prompt
from test_runs_api import authorize, make_client

from workbench.secret import cookie_for
from workbench.server.routes_shots import MAX_BYTES

FIELD = {"name": "log", "type": "screen-log", "screen": "d890-list@1"}
STEPS = [
    prompt("first"),
    {"id": "copy-log", "block": "input", "text": "Copy the log", "bind": "run", "fields": [FIELD]},
    prompt("last"),
]
UID = "copy-log#1"
JPEG = b"\xff\xd8\xff\xe0" + b"photo" * 40 + b"\xff\xd9"
QUERY = {
    "field": "log",
    "sx": 100,
    "sy": 200,
    "sw": 640,
    "sh": 512,
    "fw": 1080,
    "fh": 1920,
    "zoom": "2.0",
    "device": "Phone",
}


class Rig:
    def __init__(self, client, folder):
        self.client, self.folder = client, folder
        self.parts = {}
        hub = client.app.state.wb.hub
        original = hub.publish_state

        def publish_state(part, value):
            self.parts[part] = value
            original(part, value)

        hub.publish_state = publish_state

    def run_dir(self):
        ref = self.client.app.state.wb.recording.current_ref()
        return ref.dir

    def shot(self, client_id="client-0001", uid=UID, body=JPEG, content_type="image/jpeg", **query):
        params = {**QUERY, "client_id": client_id, **query}
        return self.client.post(
            f"/api/runs/current/steps/{quote(uid, safe='')}/shots",
            params=params,
            content=body,
            headers={"Content-Type": content_type},
        )

    def url(self, tail, uid=UID):
        return f"/api/runs/current/steps/{quote(uid, safe='')}/shots{tail}"

    def screens(self):
        return self.parts["screens"]["fields"]["log"]


@pytest.fixture
def rig(tmp_path):
    folder = tmp_path / "rig"
    make_project(folder, STEPS)
    with make_client(tmp_path / "data", projects=[folder], screen_reader={"engine": "off"}) as client:
        authorize(client)
        assert client.post("/api/projects/current", json={"id": "rig"}).status_code == 200
        assert client.post("/api/runs", json={"timeline": "t"}).status_code == 200
        rig = Rig(client, folder)
        assert client.post("/api/runs/current/steps/first%231/next").status_code == 200
        yield rig


def test_nothing_is_taken_without_the_token(rig):
    rig.client.headers.pop("Authorization")
    assert rig.shot().status_code == 401
    assert rig.client.get(f"/api/runs/current/inputs/{quote(UID, safe='')}/log/s01.jpg").status_code == 401
    assert rig.client.delete(rig.url("/last", UID), params={"field": "log"}).status_code == 401


def test_a_cookie_post_needs_the_origin_but_a_bearer_one_does_not(rig):
    token = rig.client.headers.pop("Authorization").split()[1]
    rig.client.cookies.set("wb", cookie_for(token))
    assert rig.shot().status_code == 403
    assert rig.client.post(rig.url("/clear"), params={"field": "log"}, json={"rev": 0}).status_code == 403
    rig.client.headers["Origin"] = "http://127.0.0.1:49152"
    assert rig.shot().status_code == 200


def test_an_upload_is_kept_as_a_read_only_file_and_the_draft_is_saved(rig):
    answer = rig.shot()
    assert answer.status_code == 200, answer.text
    shot = answer.json()["shot"]
    assert (shot["id"], shot["n"], shot["state"], shot["frame"], shot["screen_box"]) == (
        "s01",
        1,
        "none",
        [1080, 1920],
        [100.0, 200.0, 640.0, 512.0],
    )
    assert shot["zoom"] == "2.0" and shot["device"] == "Phone" and shot["bytes"] == len(JPEG)
    assert shot["url"] == "/api/runs/current/inputs/copy-log%231/log/s01.jpg"
    folder = rig.run_dir() / "inputs" / UID / "log"
    assert stat.S_IMODE((folder / "s01.jpg").stat().st_mode) == 0o444
    assert (folder / "s01.jpg").read_bytes() == JPEG
    draft = json.loads((folder / "draft.json").read_text(encoding="utf-8"))
    assert draft["state"] == "open" and [item["id"] for item in draft["shots"]] == ["s01"]
    assert [item.name for item in folder.iterdir() if item.name.startswith(".")] == []  # no temp file is left


def test_the_screens_part_has_the_documented_shape_and_no_image_bytes(rig):
    rig.shot()
    part = rig.parts["screens"]
    assert part["uid"] == UID and part["run"].count("/") == 1
    field = part["fields"]["log"]
    assert set(field) == {
        "screen",
        "rev",
        "shots",
        "rows",
        "gaps",
        "reading",
        "text",
        "plain",
        "plain_rev",
        "dropped",
        "dropped_rows",
        "unnumbered",
        "reader",
        "crop",
    }
    assert (
        set(field["screen"]) == {"ref", "size", "ignore", "regions", "rows"} and field["screen"]["ref"] == "d890-list@1"
    )
    assert field["reader"] == {
        "engine": "off",
        "label": "No reader",
        "problem": "No reader is set up: type the rows",
        "sends_photos": False,
    }
    assert set(field["shots"][0]) >= {
        "id",
        "n",
        "client_id",
        "at",
        "device",
        "frame",
        "screen_box",
        "zoom",
        "bytes",
        "state",
        "reader",
        "error",
        "url",
        "rows",
    }
    assert "photophoto" not in json.dumps(part)
    assert rig.client.app.state.wb.engine.view()["current"]["screens"] is True


def test_the_part_is_there_and_empty_when_the_step_starts_and_gone_on_other_steps(rig):
    field = rig.screens()
    assert (field["shots"], field["rows"], field["rev"]) == ([], [], 0)
    rig.client.post("/api/runs/current/steps/copy-log%231/input", json={"values": {"log": "1 x"}})
    assert rig.parts["screens"] is None
    assert rig.client.app.state.wb.engine.view()["current"]["screens"] is False


def test_a_chunked_body_under_the_cap_is_accepted(rig):
    def stream():
        yield JPEG[:20]
        yield JPEG[20:]

    answer = rig.client.post(
        f"/api/runs/current/steps/{quote(UID, safe='')}/shots",
        params={**QUERY, "client_id": "client-chunk-ok"},
        content=stream(),
        headers={"Content-Type": "image/jpeg"},
    )
    assert answer.status_code == 200, answer.text
    assert (rig.run_dir() / "inputs" / UID / "log" / "s01.jpg").read_bytes() == JPEG


def test_a_chunked_body_over_the_cap_is_refused_and_leaves_no_part_file(rig):
    chunk = b"x" * (256 * 1024)

    def stream():
        sent = 0
        while sent <= MAX_BYTES:
            yield chunk
            sent += len(chunk)

    answer = rig.client.post(
        f"/api/runs/current/steps/{quote(UID, safe='')}/shots",
        params={**QUERY, "client_id": "client-chunk-big"},
        content=stream(),
        headers={"Content-Type": "image/jpeg"},
    )
    assert answer.status_code == 413
    assert answer.json() == {"error": "That photo is too big (over 8 MB)"}
    folder = rig.run_dir() / "inputs" / UID / "log"
    assert [item.name for item in folder.glob(".upload-*.part")] == []


def test_a_content_length_that_lies_low_is_refused_by_the_byte_count(rig):
    over = b"\xff\xd8" + b"0" * (MAX_BYTES - 3) + b"\xff\xd9"
    answer = rig.client.post(
        f"/api/runs/current/steps/{quote(UID, safe='')}/shots",
        params={**QUERY, "client_id": "client-lie-len"},
        content=over,
        headers={"Content-Type": "image/jpeg", "Content-Length": "64"},
    )
    assert answer.status_code == 413
    assert not (rig.run_dir() / "inputs" / UID / "log" / "s01.jpg").exists()


def test_a_photo_that_is_too_big_is_refused_with_plain_words(rig):
    big = b"\xff\xd8" + b"0" * (MAX_BYTES - 4) + b"\xff\xd9"
    assert len(big) == MAX_BYTES
    assert rig.shot(body=big).status_code == 200
    over = b"\xff\xd8" + b"0" * (MAX_BYTES - 3) + b"\xff\xd9"
    answer = rig.shot("client-0002", body=over)
    assert answer.status_code == 413
    assert answer.json() == {"error": "That photo is too big (over 8 MB)"}
    assert not (rig.run_dir() / "inputs" / UID / "log" / "s02.jpg").exists()


def test_a_body_that_is_not_a_jpeg_is_refused(rig):
    for body in (b"GIF89a....", b"\xff\xd8 no end", b"", b"\xff\xd8\xff\xd9\x00\x00"):
        answer = rig.shot(body=body)
        assert answer.status_code == 400, body
        assert answer.json() == {"error": "That is not a JPEG photo"}
    assert rig.shot(content_type="image/png").status_code == 415
    assert rig.screens()["shots"] == []


def test_the_numbers_in_the_query_are_checked(rig):
    assert rig.shot(client_id="short").status_code == 422
    assert rig.shot(zoom="two").status_code == 422
    assert rig.shot(sw=-1).status_code == 422
    assert rig.shot(device="x" * 41).status_code == 422
    assert rig.shot(fw="NaN").status_code == 422
    assert rig.shot(sw=5000, fw=1080).status_code == 400  # the outline does not fit the frame
    assert rig.shot(zoom="2.0 digital").status_code == 200


def test_the_same_client_id_returns_the_same_shot(rig):
    first = rig.shot("client-aaaa").json()
    again = rig.shot("client-aaaa")
    assert again.status_code == 200 and again.json()["shot"]["id"] == first["shot"]["id"] == "s01"
    assert len(rig.screens()["shots"]) == 1
    assert rig.shot("client-bbbb").json()["shot"]["id"] == "s02"
    assert sorted(item.name for item in (rig.run_dir() / "inputs" / UID / "log").glob("*.jpg")) == [
        "s01.jpg",
        "s02.jpg",
    ]


def test_part_rows_returns_a_jpeg_smaller_than_the_frame(rig):
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (1080, 1920), (30, 30, 30)).save(buffer, format="JPEG")
    rig.shot(body=buffer.getvalue())
    full = rig.client.get("/api/runs/current/inputs/copy-log%231/log/s01.jpg")
    crop = rig.client.get("/api/runs/current/inputs/copy-log%231/log/s01.jpg?part=rows")
    assert full.status_code == crop.status_code == 200
    assert len(crop.content) < len(full.content)
    assert rig.screens()["crop"] is True


def test_part_rows_is_not_available_without_pillow(rig, monkeypatch):
    rig.shot()
    monkeypatch.setattr("workbench.reader.crop.pillow_available", lambda: False)
    answer = rig.client.get("/api/runs/current/inputs/copy-log%231/log/s01.jpg?part=rows")
    assert answer.status_code == 404
    assert answer.json()["error"] == "Not available"


def test_a_finished_runs_photo_is_served_after_another_run_starts(rig):
    rig.shot()
    ref = rig.client.app.state.wb.recording.current_ref()
    path = f"/api/runs/{ref.project}/{ref.id}/inputs/copy-log%231/log/s01.jpg"
    assert rig.client.get(path).content == JPEG
    assert rig.client.post("/api/runs/current/abort", json={"reason": "done for test"}).status_code == 200
    assert rig.client.post("/api/runs", json={"timeline": "t"}).status_code == 200
    assert rig.client.post("/api/runs/current/steps/first%231/next").status_code == 200
    again = rig.client.get(path)
    assert again.status_code == 200 and again.content == JPEG


def test_the_frame_is_served_with_no_store_and_the_strict_policy(rig):
    rig.shot()
    answer = rig.client.get("/api/runs/current/inputs/copy-log%231/log/s01.jpg")
    assert answer.status_code == 200 and answer.content == JPEG
    assert answer.headers["content-type"] == "image/jpeg"
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'"
    ref = rig.client.app.state.wb.recording.current_ref()
    named = rig.client.get(f"/api/runs/{ref.project}/{ref.id}/inputs/copy-log%231/log/s01.jpg")
    assert named.status_code == 200 and named.content == JPEG
    assert rig.client.get("/api/runs/current/inputs/copy-log%231/log/s09.jpg").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/runs/current/inputs/..%2F..%2Frun.json/log/s01.jpg",
        "/api/runs/current/inputs/copy-log%231/..%2F..%2F..%2Frun.json/s01.jpg",
        "/api/runs/current/inputs/copy-log%231/log/..%2Frun.json",
        "/api/runs/current/inputs/copy-log%231/log/s01.jpg%00",
        "/api/runs/current/inputs/copy-log%231/Log/s01.jpg",
        "/api/runs/current/inputs/copy-log%231/log/x01.jpg",
        "/api/runs/..%2F..%2F/x/inputs/copy-log%231/log/s01.jpg",
    ],
)
def test_a_path_that_climbs_out_of_the_run_finds_nothing(rig, path):
    rig.shot()
    assert rig.client.get(path).status_code in (404, 422)


def test_a_traversal_in_the_step_or_the_field_never_writes_outside_the_run(rig, tmp_path):
    assert rig.shot(uid="..%2Fx#1").status_code in (404, 422)
    assert rig.shot(field="../log").status_code == 422
    assert rig.shot(field="log/../../x").status_code == 422
    assert rig.shot(uid="nobody#1").status_code == 404  # a well-formed uid that is not a step of this run
    assert rig.shot(field="other").status_code == 404
    assert not any(item.name.endswith(".jpg") for item in (tmp_path / "data").rglob("*") if "copy-log" not in str(item))


def test_the_route_is_not_taken_by_the_step_verb_route(rig):
    # `.../steps/{uid}/{verb}` 422s a verb it does not know: the shots route must be found first
    assert rig.shot().status_code == 200
    missing = rig.client.post(f"/api/runs/current/steps/{quote(UID, safe='')}/shots", json={})
    assert (
        missing.status_code == 422 and missing.json()["detail"][0]["loc"][0] == "query"
    )  # the shots route's own check


def test_a_photo_for_a_step_that_has_not_started_is_refused_without_keeping_it(tmp_path):
    folder = tmp_path / "rig"
    make_project(folder, STEPS)
    with make_client(tmp_path / "data", projects=[folder], screen_reader={"engine": "off"}) as client:
        authorize(client)
        assert client.post("/api/projects/current", json={"id": "rig"}).status_code == 200
        assert client.post("/api/runs", json={"timeline": "t"}).status_code == 200
        answer = client.post(
            f"/api/runs/current/steps/{quote(UID, safe='')}/shots",
            params={**QUERY, "client_id": "client-early"},
            content=JPEG,
            headers={"Content-Type": "image/jpeg", "Origin": "http://127.0.0.1:49152"},
        )
        assert answer.status_code == 409
        assert answer.json() == {"error": "This step has not started yet.", "stale": True}
        run_dir = client.app.state.wb.recording.current_ref().dir
        shot_folder = run_dir / "inputs" / UID / "log"
        assert not shot_folder.exists() or list(shot_folder.rglob("*.jpg")) == []


def test_a_photo_for_a_step_that_has_finished_is_kept_as_an_orphan(rig):
    assert (
        rig.client.post("/api/runs/current/steps/copy-log%231/input", json={"values": {"log": "1 typed"}}).status_code
        == 200
    )
    answer = rig.shot("client-late1")
    assert answer.status_code == 409
    assert answer.json() == {
        "error": "This step is finished. The photo was kept in the run folder.",
        "stale": True,
        "kept": True,
    }
    kept = rig.run_dir() / "inputs" / UID / "log" / "orphans" / "client-late1.jpg"
    assert kept.read_bytes() == JPEG
    assert rig.shot("client-late1").status_code == 409  # sent again: one record
    record = json.loads((rig.run_dir() / "run.json").read_text(encoding="utf-8"))
    assert [
        (item["step_uid"], item["field"], item["client_id"], item["device"]) for item in record["screen_orphans"]
    ] == [(UID, "log", "client-late1", "Phone")]
    assert rig.parts["screens"] is None or rig.parts["screens"]["uid"] != UID


def test_undo_last_removes_the_newest_shot_and_its_file(rig):
    rig.shot("client-0001")
    rig.shot("client-0002")
    folder = rig.run_dir() / "inputs" / UID / "log"
    answer = rig.client.delete(rig.url("/last"), params={"field": "log"})
    assert answer.status_code == 200 and [item["id"] for item in answer.json()["shots"]] == ["s01"]
    assert not (folder / "s02.jpg").exists() and (folder / "s01.jpg").exists()
    assert [item["id"] for item in rig.screens()["shots"]] == ["s01"]
    rig.client.delete(rig.url("/last"), params={"field": "log"})
    assert rig.client.delete(rig.url("/last"), params={"field": "log"}).status_code == 409


def test_clear_needs_the_newest_revision_and_removes_every_file(rig):
    rig.shot("client-0001")
    rev = rig.shot("client-0002").json()["rev"]
    stale = rig.client.post(rig.url("/clear"), params={"field": "log"}, json={"rev": rev - 1})
    assert stale.status_code == 409 and stale.json() == {"error": "A new screen arrived; check it first"}
    assert rig.client.post(rig.url("/clear"), params={"field": "log"}, json={}).status_code == 400
    folder = rig.run_dir() / "inputs" / UID / "log"
    assert rig.client.post(rig.url("/clear"), params={"field": "log"}, json={"rev": rev}).status_code == 200
    assert list(folder.glob("*.jpg")) == [] and rig.screens()["shots"] == []


def test_dropping_a_row_removes_it_and_drop_false_brings_it_back(rig):
    rig.shot()
    engine = rig.client.app.state.wb.engine
    engine._run.drafts[(UID, "log")].mark("s01", "reading")
    engine.shot_read(
        engine._run.ref,
        UID,
        "log",
        "s01",
        type(
            "R",
            (),
            {
                "rows": [
                    type("Row", (), {"badge": 1, "text": "a", "doubt": (), "cut": False})(),
                    type("Row", (), {"badge": 2, "text": "b", "doubt": (), "cut": False})(),
                ],
                "reader": "fake",
            },
        )(),
        None,
    )
    rev = rig.screens()["rows"][1]["rev"]
    drop = rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"badge": 2, "drop": True, "rev": rev})
    assert drop.status_code == 200
    field = drop.json()
    assert field["dropped"] == [2] and [row["badge"] for row in field["rows"]] == [1]
    assert field["dropped_rows"] == [{"badge": 2, "rev": 1}]
    assert rig.screens()["dropped_rows"] == [{"badge": 2, "rev": 1}]
    assert field["text"] == "1 a"
    back = rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"badge": 2, "drop": False, "rev": 1})
    assert back.status_code == 200
    assert back.json()["dropped"] == [] and [row["badge"] for row in back.json()["rows"]] == [1, 2]
    assert back.json()["dropped_rows"] == []


def test_a_row_edit_with_a_stale_revision_answers_with_the_current_row(rig):
    rig.shot()
    engine = rig.client.app.state.wb.engine
    engine.shot_read(
        engine._run.ref,
        UID,
        "log",
        "s01",
        type(
            "R",
            (),
            {"rows": [type("Row", (), {"badge": 1, "text": "P2 SO", "doubt": (), "cut": False})()], "reader": "fake"},
        )(),
        None,
    )
    edit = rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"badge": 1, "text": "P2 S0", "rev": 0})
    assert edit.status_code == 200 and edit.json()["rows"][0]["text"] == "P2 S0"
    stale = rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"badge": 1, "text": "other", "rev": 0})
    assert stale.status_code == 409
    body = stale.json()
    assert body["error"] == "Changed on another device"
    assert (body["row"]["badge"], body["row"]["text"], body["row"]["rev"]) == (1, "P2 S0", 1)
    plain = rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"plain": "1 by hand", "rev": 0})
    assert plain.status_code == 200 and rig.screens()["text"] == "1 by hand" and rig.screens()["plain"] == "1 by hand"
    assert (
        rig.client.patch(rig.url("/rows"), params={"field": "log"}, json={"badge": 1, "text": "x"}).status_code == 400
    )


def test_a_submit_that_saw_an_older_screen_is_refused_and_a_current_one_records_the_screens(rig):
    first = rig.shot("client-0001").json()["rev"]
    rig.shot("client-0002")
    path = f"/api/runs/current/steps/{quote(UID, safe='')}/input"
    refused = rig.client.post(path, json={"values": {"log": "1 a"}, "shots": {"log": {"rev": first}}})
    assert refused.status_code == 409 and refused.json()["error"] == "A new screen arrived; check it, then submit"
    assert (
        rig.client.post(path, json={"values": {"log": "1 a"}}).status_code == 409
    )  # a page that sent no revision at all
    rev = rig.screens()["rev"]
    assert (
        rig.client.post(
            path, json={"values": {"log": "1 a\n2 b"}, "shots": {"log": {"rev": rev}}, "device": "Phone"}
        ).status_code
        == 200
    )
    record = json.loads((rig.run_dir() / "run.json").read_text(encoding="utf-8"))
    entry = record["inputs"][0]
    assert entry["values"] == {"log": "1 a\n2 b"}
    assert entry["screens"] == {
        "log": {"shots": ["s01", "s02"], "screen": "d890-list@1", "readers": [], "edited_rows": 0, "plain": False}
    }
    assert record["screen_drafts"] == [{"step_uid": UID, "field": "log", "state": "submitted", "shots": ["s01", "s02"]}]
    draft = json.loads((rig.run_dir() / "inputs" / UID / "log" / "draft.json").read_text(encoding="utf-8"))
    assert draft["state"] == "submitted"


def test_a_typed_log_with_no_screens_is_unchanged(rig):
    answer = rig.client.post("/api/runs/current/steps/copy-log%231/input", json={"values": {"log": "1 typed"}})
    assert answer.status_code == 200
    record = json.loads((rig.run_dir() / "run.json").read_text(encoding="utf-8"))
    assert "screens" not in record["inputs"][0] and record.get("screen_drafts") == []


def test_the_disk_cap_stops_a_photo_in_the_recorders_words(rig):
    rig.client.app.state.wb.recording.cfg.disk_cap_bytes = 1
    answer = rig.shot()
    assert answer.status_code == 409
    assert answer.json() == {"error": "Recording disk cap reached. Free some room or raise the cap."}
    assert rig.screens()["shots"] == []
    assert list((rig.run_dir() / "inputs" / UID / "log").glob("*")) == []
