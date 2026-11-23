"""The reader lane and the readers: a photo is read in the background and the step never waits for it."""

import threading
import time

import pytest
from run_helpers import make_engine, prompt

from workbench.reader import FakeReader, OffReader, ReadError, Row, ShotImage, build_reader, mark_confusions
from workbench.run.engine import RunError
from workbench.screen_presets import resolve_preset
from workbench.server.reader_lane import ReaderLane

JPEG = b"\xff\xd8photo\xff\xd9"
UID = "log#1"
STEPS = [
    {
        "id": "log",
        "block": "input",
        "text": "Copy",
        "bind": "run",
        "fields": [{"name": "rows", "type": "screen-log", "screen": "d890-list@1"}],
    },
    prompt("after"),
]


def rig(tmp_path, reader, **kw):
    lane = ReaderLane(reader, **kw)
    engine, _recorder, _clock, hub, _store = make_engine(tmp_path, STEPS, reader=reader, reader_lane=lane)
    lane.attach(engine)
    ref = engine.start(None, "t")
    return engine, lane, hub, ref


def upload(engine, ref, client_id):
    folder = engine.store.path(ref, f"inputs/{UID}/rows")
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / f".up-{client_id}.part"
    temp.write_bytes(JPEG)
    meta = {
        "client_id": client_id,
        "frame": (1080, 1920),
        "screen_box": (0, 0, 10, 10),
        "zoom": "1.0",
        "device": "",
        "bytes": 9,
    }
    return engine.add_shot(UID, "rows", temp, meta)


def field(hub):
    return hub.parts["screens"]["fields"]["rows"]


def wait_for(check, what, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    pytest.fail(f"Timed out waiting for {what}")


def image(n=1):
    return ShotImage(JPEG, (1080, 1920), (0, 0, 10, 10), resolve_preset("d890-list@1"), n)


def test_the_fake_reader_gives_four_sample_rows_a_shot_and_wraps():
    reader = FakeReader()
    first = reader.read(image(1), 5)
    assert [(row.badge, row.text) for row in first.rows][:2] == [(1, "P2 S0 done 15/"), (2, "rx 15 ref 8 ok")]
    assert [row.badge for row in reader.read(image(2), 5).rows] == [5, 6, 7, 8]
    assert [row.badge for row in reader.read(image(4), 5).rows] == [1, 2, 3, 4]  # wraps after the 12 sample rows
    assert first.reader == "fake" and first.rows[0].doubt == (4,)  # the 0 in "S0"
    assert all(not row.doubt for row in first.rows[1:])


def test_the_fake_reader_marks_a_row_as_cut_when_it_reaches_max_chars():
    preset = resolve_preset("d890-list@1").model_copy(deep=True)
    preset.sample = [(1, "x" * preset.rows.max_chars), (2, "short"), (3, "c"), (4, "d")]
    reading = FakeReader().read(ShotImage(JPEG, (1, 1), (0, 0, 1, 1), preset, 1), 5)
    assert [row.cut for row in reading.rows] == [True, False, False, False]


def test_the_off_reader_cannot_read_and_says_so():
    assert OffReader().problem() == "No reader is set up: type the rows"
    with pytest.raises(ReadError):
        OffReader().read(image(), 5)


def test_build_reader_picks_off_fake_or_the_demo_reader():
    assert build_reader({}, {}, demo=False).name == "off"
    assert build_reader({"engine": "off"}, {}, demo=True).name == "off"
    demo = build_reader({}, {}, demo=True)
    assert (demo.name, demo.delay_s) == ("fake", 0.8)
    assert build_reader({"engine": "fake", "delay_s": 0}, {}, demo=False).delay_s == 0


def test_a_photo_is_read_in_the_background_and_its_rows_arrive(tmp_path):
    engine, lane, hub, ref = rig(tmp_path, FakeReader())
    try:
        added = upload(engine, ref, "client-0001")
        assert added["shot"]["state"] == "reading" and field(hub)["reading"] == 1
        wait_for(lambda: field(hub)["shots"][0]["state"] == "read", "the read")
        shot = field(hub)["shots"][0]
        assert (shot["reader"], shot["error"]) == ("fake", None)
        assert [row["badge"] for row in field(hub)["rows"]] == [1, 2, 3, 4] and field(hub)["reading"] == 0
        assert field(hub)["text"].startswith("1 P2 S0 done 15/\n2 rx 15 ref 8 ok")
        saved = engine.store.path(ref, f"inputs/{UID}/rows/draft.json").read_text(encoding="utf-8")
        assert '"state": "read"' in saved
    finally:
        lane.shutdown()


def test_a_slow_read_does_not_hold_up_a_step_command(tmp_path):
    engine, lane, _hub, ref = rig(tmp_path, FakeReader(delay_s=1.0))
    try:
        upload(engine, ref, "client-0001")
        began = time.monotonic()
        with pytest.raises(RunError) as ask:
            engine.command(UID, "skip", {})  # the engine lock is free while the photo is read
        assert time.monotonic() - began < 0.5 and ask.value.fields == {"discard": "confirm"}
        engine.command(UID, "skip", {"discard": True})
        assert time.monotonic() - began < 0.5
        assert engine.view()["current"]["uid"] == "after#1"
    finally:
        lane.shutdown()


def test_a_read_that_exceeds_the_timeout_fails_and_the_lane_carries_on(tmp_path):
    class Hang(FakeReader):
        calls = 0

        def read(self, shot, timeout_s):
            Hang.calls += 1
            if Hang.calls == 1:
                time.sleep(timeout_s * 10)
            return super().read(shot, timeout_s)

    engine, lane, hub, ref = rig(tmp_path, Hang(), timeout_s=0.25)
    try:
        upload(engine, ref, "client-0001")
        upload(engine, ref, "client-0002")
        wait_for(lambda: field(hub)["shots"][0]["state"] == "failed", "the timeout", seconds=3)
        assert field(hub)["shots"][0]["error"] == "Not read: it took too long"
        wait_for(lambda: field(hub)["shots"][1]["state"] == "read", "the second read", seconds=3)
    finally:
        lane.shutdown()


def test_the_lane_reads_one_photo_at_a_time_in_order(tmp_path):
    seen, gate = [], threading.Event()

    class Slow(FakeReader):
        def read(self, shot, timeout_s):
            seen.append(("start", shot.n))
            gate.wait(2)
            seen.append(("end", shot.n))
            return super().read(shot, timeout_s)

    engine, lane, hub, ref = rig(tmp_path, Slow())
    try:
        upload(engine, ref, "client-0001")
        upload(engine, ref, "client-0002")
        time.sleep(0.2)
        assert seen == [("start", 1)]  # the second waits its turn
        gate.set()
        wait_for(lambda: [s["state"] for s in field(hub)["shots"]] == ["read", "read"], "both reads")
        assert seen == [("start", 1), ("end", 1), ("start", 2), ("end", 2)]
    finally:
        lane.shutdown()


def test_a_read_for_a_shot_undone_meanwhile_is_dropped(tmp_path):
    engine, lane, hub, ref = rig(tmp_path, FakeReader(delay_s=0.4))
    try:
        upload(engine, ref, "client-0001")
        time.sleep(0.1)  # the read has started
        engine.undo_shot(UID, "rows")
        time.sleep(0.6)
        assert field(hub)["shots"] == [] and field(hub)["rows"] == []
        upload(engine, ref, "client-0002")  # never mistaken for the undone s01: ids are not reused
        assert field(hub)["shots"][0]["id"] == "s02"
        wait_for(lambda: field(hub)["shots"][0]["state"] == "read", "the second read")
    finally:
        lane.shutdown()


def test_a_failed_read_says_why_and_can_be_asked_again(tmp_path):
    class Flaky(FakeReader):
        calls = 0

        def read(self, shot, timeout_s):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ReadError("The picture is too dark")
            return super().read(shot, timeout_s)

    engine, lane, hub, ref = rig(tmp_path, Flaky())
    try:
        upload(engine, ref, "client-0001")
        wait_for(lambda: field(hub)["shots"][0]["state"] == "failed", "the failure")
        assert field(hub)["shots"][0]["error"] == "Not read: The picture is too dark"
        engine.read_again(UID, "rows", "s01")
        assert field(hub)["shots"][0]["state"] == "reading"
        wait_for(lambda: field(hub)["shots"][0]["state"] == "read", "the second read")
    finally:
        lane.shutdown()


def test_a_reader_that_breaks_is_reported_in_plain_words_and_the_lane_goes_on(tmp_path):
    class Broken(FakeReader):
        def read(self, shot, timeout_s):
            raise RuntimeError("secret traceback")

    engine, lane, hub, ref = rig(tmp_path, Broken())
    try:
        upload(engine, ref, "client-0001")
        wait_for(lambda: field(hub)["shots"][0]["state"] == "failed", "the failure")
        assert field(hub)["shots"][0]["error"] == "Not read: the reader failed"
    finally:
        lane.shutdown()


def test_with_the_off_reader_shots_are_marked_none_and_nothing_is_queued(tmp_path):
    engine, lane, hub, ref = rig(tmp_path, OffReader())
    try:
        added = upload(engine, ref, "client-0001")
        assert added["shot"]["state"] == "none" and field(hub)["reading"] == 0
        assert field(hub)["reader"]["problem"] == "No reader is set up: type the rows"
        with pytest.raises(RunError) as refused:
            engine.read_again(UID, "rows", "s01")
        assert str(refused.value) == "No reader is set up: type the rows"
        assert lane._thread is None  # the worker never started
    finally:
        lane.shutdown()


@pytest.mark.parametrize(
    ("text", "doubt"),
    [
        ("0C 5S", (4,)),
        ("OC 1A", (0,)),
        ("1I", (1,)),
        ("2l", (1,)),
        ("5B", (1,)),
        ("BASS", ()),
        ("ICE", ()),
        ("SOS 1", ()),
    ],
)
def test_mark_confusions_flags_lookalike_letters_not_digits(text, doubt):
    assert mark_confusions(Row(1, text, ())).doubt == doubt
    assert mark_confusions(Row(None, "hello", ())).doubt == ()


def test_the_lane_marks_lookalikes_on_a_hex_row(tmp_path):
    from workbench.reader import Reading

    class HexSample(FakeReader):
        def read(self, shot, timeout_s):
            began = time.monotonic()
            return Reading([Row(1, "5B", (), False)], self.name, round(time.monotonic() - began, 3))

    engine, lane, hub, ref = rig(tmp_path, HexSample())
    try:
        upload(engine, ref, "client-0001")
        wait_for(lambda: field(hub)["shots"][0]["state"] == "read", "the hex row")
        assert field(hub)["rows"][0]["doubt"] == [1]
    finally:
        lane.shutdown()


def test_a_reader_with_a_problem_marks_the_shot_failed(tmp_path):
    class Blocked(FakeReader):
        def problem(self):
            return "Need a key first"

    engine, lane, hub, ref = rig(tmp_path, Blocked())
    try:
        upload(engine, ref, "client-0001")
        shot = field(hub)["shots"][0]
        assert shot["state"] == "failed" and shot["error"] == "Not read: Need a key first"
        assert lane._thread is None
    finally:
        lane.shutdown()


def test_shutdown_joins_the_worker_and_later_reads_are_ignored(tmp_path):
    engine, lane, _hub, ref = rig(tmp_path, FakeReader())
    upload(engine, ref, "client-0001")
    thread = lane._thread
    lane.shutdown()
    assert not thread.is_alive()
    lane.submit(ref, UID, "rows", "s01")
    assert lane._queue.empty() or lane._queue.get_nowait() is None
