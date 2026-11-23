import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from workbench.store.disk import DiskCapError, ensure_room, predict, usage_by_project
from workbench.store.paths import PathError, inside
from workbench.store.runs import RunStore


def test_inside_rejects_escaping_and_in_root_symlinks(tmp_path):
    (tmp_path / "target").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "target")
    assert inside(tmp_path, Path("target/capture")) == tmp_path / "target/capture"
    for path in ("link", "link/capture", "link/../target", "../escape"):
        with pytest.raises(PathError):
            inside(tmp_path, Path(path))


def test_disk_prediction_and_usage(tmp_path):
    project = tmp_path / "default" / "run"
    project.mkdir(parents=True)
    iq = project / "iq.u8"
    iq.write_bytes(bytes(1200))
    (project / "link").symlink_to(iq)
    assert usage_by_project(tmp_path) == {"default": 1200}
    assert predict(240000, 1) == 2480000
    ensure_room(500, cap=1700, used=1200, free_bytes=500)
    with pytest.raises(DiskCapError, match="disk cap"):
        ensure_room(501, cap=1700, used=1200)
    with pytest.raises(DiskCapError, match="free disk"):
        ensure_room(500, cap=1700, used=1200, free_bytes=499)


def test_run_lifecycle(tmp_path):
    store = RunStore(tmp_path, 10000000)
    first = store.create("default", "free", {"dongle": {"sample_rate": 240000}})
    second = store.create("default", "free", {"label": "Second"})
    assert first.id != second.id
    assert (first.dir / "results").is_dir()
    assert first.dir == tmp_path / "runs" / "default" / first.id
    assert len(store.list("default")) == 2
    assert store.list("absent") == []
    store.discard(second)
    assert not second.dir.exists()

    mark = {"t": 1, "key": "1", "nonce": "one", "label": "Voice"}
    assert store.add_mark(first, mark) == mark
    assert store.add_mark(first, {**mark, "t": 5}) == mark
    iq = first.dir / "iq.u8"
    iq.write_bytes(b"\x00\xff")
    store.recover()
    record = store.read(first)
    assert record["state"] == "interrupted"
    assert record["bytes"] == 2
    assert record["marks"] == [mark]
    assert iq.stat().st_mode & 0o777 == 0o444
    store.recover()
    assert store.read(first) == record


def test_recover_closes_an_open_screen_draft_and_fails_reads_that_never_came_back(tmp_path):
    from workbench.run.screens import Draft

    store = RunStore(tmp_path, 10**9)
    ref = store.create("default", "free", {})
    draft = Draft("log#1", "rows", "d890-list@1")
    for client in ("client-0001", "client-0002"):
        shot = draft.add_shot(client, "t", "", (1, 1), (0, 0, 1, 1), "1.0", 1)
    draft.mark(shot.id, "reading")
    path = ref.dir / "inputs" / "log#1" / "rows" / "draft.json"
    draft.save(path)
    (ref.dir / "inputs" / "log#1" / "rows" / "s01.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    store.recover()
    closed = store.read(ref)["screen_drafts"]
    assert closed == [
        {
            "step_uid": "log#1",
            "field": "rows",
            "state": "abandoned",
            "shots": ["s01", "s02"],
            "reason": "the workbench stopped",
        }
    ]
    again = Draft.load(path)
    assert (again.state, again.reason) == ("abandoned", "the workbench stopped")
    assert (again.shots[1].state, again.shots[1].error) == ("failed", "Not read: the workbench restarted")
    assert (ref.dir / "inputs" / "log#1" / "rows" / "s01.jpg").exists()  # the photos stay
    store.recover()
    assert store.read(ref)["screen_drafts"] == closed  # closed once


def _demo_recorder(output):
    return [
        sys.executable,
        "-I",
        "-m",
        "workbench.recorder",
        "--source",
        "demo",
        "--freq",
        "433350000",
        "--rate",
        "240000",
        "--gain",
        "auto",
        "--ppm",
        "0",
        "--dagc",
        "off",
        "--max-samples",
        "14400000",
        str(output),
    ]


@pytest.mark.parametrize("matches", [True, False])
def test_recover_only_kills_a_recorder_for_that_run(tmp_path, matches):
    store = RunStore(tmp_path, 10000000)
    ref = store.create("default", "free", {"dongle": {"sample_rate": 240000}})
    iq = ref.dir / "iq.u8"
    output = iq if matches else tmp_path / "iq.u8"
    with subprocess.Popen(_demo_recorder(output), start_new_session=True) as child:
        try:
            deadline = time.monotonic() + 5
            while not output.with_name("rec.json").exists():
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.025)
            store.update(ref, recorder={"pid": child.pid, "pgid": child.pid})
            if matches:
                # Suspend the simulated receiver so recovery has to escalate past TERM.
                os.kill(child.pid, signal.SIGSTOP)
            store.recover()
            assert store.read(ref)["state"] == "interrupted"
            if matches:
                assert child.wait(timeout=2) == -signal.SIGKILL
                assert iq.stat().st_mode & 0o777 == 0o444
                assert store.read(ref)["bytes"] == iq.stat().st_size > 0
            else:
                assert child.poll() is None
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)


def test_recorder_does_not_open_iq_if_start_pipe_closes(tmp_path):
    output = tmp_path / "iq.u8"
    argv = [*_demo_recorder(output), "--wait-for-start"]
    subprocess.run(argv, input=b"", check=True, timeout=5)
    assert not output.exists()
    assert not output.with_name("rec.json").exists()


def _stale_action_run(store, argv, pgid):
    ref = store.create("default", "timeline", {"timeline_id": "t"})
    steps = [
        {
            "uid": "send#1",
            "step_id": "send",
            "block": "action",
            "status": "active",
            "wall_end": None,
            "action": {"id": "send6", "kind": "action", "status": "running", "argv": argv, "pgid": pgid},
        },
    ]
    store.update(ref, steps=steps, state="stopped")  # a run whose recording had ended but whose command had not
    return ref


@pytest.mark.parametrize("honest", [True, False])
def test_recover_stops_a_command_the_server_left_running_only_if_it_is_still_that_command(tmp_path, honest):
    argv = [sys.executable, "-c", "import time; time.sleep(300)"]
    command = subprocess.Popen(argv, start_new_session=True)
    try:
        store = RunStore(tmp_path, 10000000)
        recorded = argv if honest else [sys.executable, "-c", "import time; time.sleep(299)"]
        ref = _stale_action_run(store, recorded, command.pid)
        store.recover()
        record = store.read(ref)
        action = record["steps"][0]["action"]
        assert action["status"] == "interrupted" and "pgid" not in action
        assert record["steps"][0]["status"] == "aborted"  # the step that was active stopped with it
        if honest:
            assert command.wait(timeout=10) < 0  # killed
        else:
            time.sleep(0.2)
            assert command.poll() is None  # not ours any more: left alone
    finally:
        if command.poll() is None:
            command.kill()
        command.wait()


def test_recover_marks_a_running_action_interrupted_even_when_its_process_is_long_gone(tmp_path):
    store = RunStore(tmp_path, 10000000)
    ref = _stale_action_run(store, ["x"], 2_000_000_000)
    store.recover()
    assert store.read(ref)["steps"][0]["action"]["status"] == "interrupted"
