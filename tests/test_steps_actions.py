# ruff: noqa: RUF059 - the engine helper returns five things and a test uses the ones it needs
"""Check and action steps driven through the run engine, with fake commands from tests/fixtures/bin."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from run_helpers import FakeClock, FakeHub, FakeRecorder, make_engine, prompt

from workbench.project import builtin_projects, load_project, validate_project
from workbench.run.engine import RunEngine, RunError
from workbench.server.action_lane import ActionLane, Job
from workbench.store.runs import RunStore

BIN = Path(__file__).parent / "fixtures" / "bin"
FIXTURES = Path(__file__).parent / "fixtures" / "projects"
PY = sys.executable
ENV = {"PATH": os.defpath, "HOME": "/tmp", "LANG": "C"}
_MADE: list = []


def lines(count=2, delay=0.0, prefix="line"):
    return [PY, str(BIN / "lines.py"), str(count), str(delay), prefix]


def build(tmp_path, steps, actions, env=None, **kw):
    lane = ActionLane(FakeHub(), grace_s=0.4)
    _MADE.append(lane)
    made = make_engine(tmp_path, steps, manifest={"actions": actions}, lane=lane, env=env or ENV, **kw)
    made[0].test_lane = lane
    return made


def check_step(step_id="c", action="probe", **extra):
    return {"id": step_id, "block": "check", "text": f"Check {step_id}", "action": action, **extra}


def action_step(step_id="a", action="act", **extra):
    return {"id": step_id, "block": "action", "text": f"Run {step_id}", "action": action, **extra}


def current(engine):
    return engine.view()["current"]


def press(engine, verb, body=None):
    return engine.command(current(engine)["uid"], verb, body)


def settle(engine, ready, seconds=15):
    """Let the lane's thread finish, then take its exit up as the engine's ticker would."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        engine.tick()
        view = engine.view()
        if ready(view):
            return view
        time.sleep(0.01)
    pytest.fail(f"Timed out. Last view: {engine.view()}")


@pytest.fixture(autouse=True)
def lanes():
    """Every lane the test built is stopped, whatever the test left running."""
    made: list = []
    global _MADE
    _MADE = made
    yield made
    for lane in made:
        lane.shutdown()


def saved_steps(store, recorder):
    return {item["uid"]: item for item in store.read(recorder.ref)["steps"]}


def test_a_check_that_exits_0_is_done_and_the_run_moves_on(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path, [check_step(), prompt("next")], {"probe": {"kind": "check", "argv": [PY, "-c", "pass"]}}
    )
    ref = engine.start(None, "t")
    first = current(engine)
    assert first["block"] == "check" and first["action"]["status"] in ("running", "ok")
    view = settle(engine, lambda view: view["current"]["step_id"] == "next")
    assert view["state"] == "running"
    record = saved_steps(store, recorder)["c#1"]
    assert record["status"] == "done"
    assert record["action"]["status"] == "ok" and record["action"]["exit"] == 0
    assert record["action"]["argv"] == [PY, "-c", "pass"]
    assert record["action"]["log"] == "actions/c#1.log" and (ref.dir / "actions" / "c#1.log").exists()
    assert record["action"]["started"] <= record["action"]["ended"]


def test_a_check_that_exits_1_is_red_with_its_output_and_can_be_overridden_with_the_device(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [check_step(), prompt("next")],
        {"probe": {"kind": "check", "argv": [PY, "-c", "print('link is down'); raise SystemExit(1)"]}},
    )
    engine.start(None, "t")
    view = settle(engine, lambda view: view["current"]["action"]["status"] == "failed")
    assert view["current"]["step_id"] == "c" and view["current"]["status"] == "failed"
    assert view["current"]["action"]["exit"] == 1
    assert engine.output("c#1")["lines"] == ["link is down"]
    clock.advance(3)
    with pytest.raises(RunError, match="Say why") as unsaid:  # an override needs a reason, like the verdict's
        press(engine, "override", {"device": "Phone"})
    assert unsaid.value.status == 400 and unsaid.value.fields == {"note": "A reason is needed"}
    with pytest.raises(RunError, match="200 characters"):
        press(engine, "override", {"note": "x" * 201})
    press(engine, "override", {"device": "Phone", "note": "  link is fine,\n the probe is flaky "})
    after = engine.view()
    assert after["current"]["step_id"] == "next"
    record = saved_steps(store, recorder)["c#1"]
    assert record["status"] == "overridden"
    assert record["override"]["device"] == "Phone" and record["override"]["at"].startswith("1970-01-12")
    assert record["override"]["note"] == "link is fine, the probe is flaky"
    assert record["action"]["status"] == "failed"  # what the command did is kept as it was


def test_an_override_is_only_for_a_check_that_did_not_pass(tmp_path):
    engine, *_ = build(
        tmp_path,
        [check_step(), action_step(confirm="Press Go when ready")],
        {
            "probe": {"kind": "check", "argv": lines(100, 0.05)},
            "act": {"kind": "action", "argv": lines()},
        },
    )
    engine.start(None, "t")
    with pytest.raises(RunError, match="Only a check that did not pass"):  # still running
        press(engine, "override")
    press(engine, "stop")
    settle(engine, lambda view: view["current"]["status"] == "failed")
    press(engine, "skip")
    assert current(engine)["step_id"] == "a"
    with pytest.raises(RunError, match="does not take that command") as other:  # an action cannot be overridden
        press(engine, "override")
    assert other.value.status == 409


def test_an_action_that_exits_3_fails_with_the_code_and_the_last_lines_and_offers_redo_and_skip(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step(), prompt("after")],
        {"act": {"kind": "action", "argv": [PY, str(BIN / "exit3.py")]}},
    )
    engine.start(None, "t")
    view = settle(engine, lambda view: view["current"]["status"] == "failed")
    action = view["current"]["action"]
    assert (action["status"], action["exit"], action["message"]) == ("failed", 3, "Exited with code 3")
    assert engine.output("a#1")["lines"] == ["about to fail", "boom"]
    press(engine, "redo")
    redone = current(engine)
    assert redone["uid"] == "a#2" and redone["attempt"] == 2
    settle(engine, lambda view: view["current"]["status"] == "failed" and view["current"]["uid"] == "a#2")
    press(engine, "skip")
    assert current(engine)["step_id"] == "after"
    steps = saved_steps(store, recorder)
    assert steps["a#1"]["status"] == "failed"  # a failed attempt stays failed when it is redone
    assert steps["a#2"]["status"] == "skipped"


def test_confirm_shows_the_argv_and_waits_for_go(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step(confirm="Check the cable first")],
        {"act": {"kind": "action", "argv": [PY, str(BIN / "lines.py"), "2", "0", "{run_id}"], "env": ["LAB_SRC"]}},
        env={**ENV, "LAB_SRC": "value"},
    )
    ref = engine.start(None, "t")
    shown = current(engine)
    action = shown["action"]
    assert action["status"] == "waiting" and shown["confirm"] == "Check the cable first"
    assert action["argv"][-1] == ref.id and action["started"] is None
    assert [piece for piece in action["parts"][-1]] == [[ref.id, True]]
    assert action["env"] == [{"name": "LAB_SRC", "set": True}]
    assert action["cwd"] == str(Path(engine._run.project_dir))
    assert not (ref.dir / "actions").exists()  # nothing ran
    time.sleep(0.2)
    engine.tick()
    assert current(engine)["action"]["status"] == "waiting"
    press(engine, "go")
    assert current(engine)["action"]["status"] == "running"
    hold = [True]
    real_drain = engine._drain

    def guarded_drain():
        if hold[0]:
            return
        real_drain()

    engine._drain = guarded_drain
    try:
        with pytest.raises(RunError, match="not waiting"):
            press(engine, "go")
    finally:
        hold[0] = False
        engine._drain = real_drain
        engine._drain()
    settle(engine, lambda view: view["state"] != "running")
    assert engine.output("a#1")["lines"] == [f"{ref.id} 1", f"{ref.id} 2"]
    assert saved_steps(store, recorder)["a#1"]["status"] == "done"


def test_the_run_json_keeps_the_resolved_argv_but_never_a_secret_value(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step()],
        {"act": {"kind": "action", "env": ["LAB_SRC"], "argv": [PY, str(BIN / "printenv.py"), "LAB_SRC"]}},
        env={**ENV, "LAB_SRC": "s3cret-token"},
    )
    ref = engine.start(None, "t")
    settle(engine, lambda view: view["state"] != "running")
    assert engine.output("a#1")["lines"][0] == "LAB_SRC=***"
    everything = json.dumps(store.read(ref)) + (ref.dir / "actions" / "a#1.log").read_text(encoding="utf-8")
    everything += json.dumps(hub.parts) + json.dumps(engine.output("a#1"))
    assert "s3cret-token" not in everything


def test_a_missing_secret_variable_disables_the_action_with_skip_and_abort(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step(), prompt("after")],
        {"act": {"kind": "action", "env": ["LAB_SRC"], "argv": lines()}},
    )
    ref = engine.start(None, "t")
    action = current(engine)["action"]
    assert action["status"] == "blocked" and action["message"] == "needs LAB_SRC in the server's environment"
    assert action["env"] == [{"name": "LAB_SRC", "set": False}]
    with pytest.raises(RunError, match="not waiting"):
        press(engine, "go")
    assert not (ref.dir / "actions").exists()
    press(engine, "skip")
    assert current(engine)["step_id"] == "after"


def test_a_placeholder_that_cannot_be_filled_fails_the_step_in_plain_words(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step(), prompt("after")],
        {"act": {"kind": "action", "argv": [PY, "{radio}"]}},  # `radio` is declared but no step has set it
    )
    engine.start(None, "t")
    shown = current(engine)
    assert shown["status"] == "failed" and shown["action"]["status"] == "error"
    assert "radio" in shown["action"]["message"]
    press(engine, "skip")
    assert current(engine)["step_id"] == "after"


def test_a_project_that_does_not_validate_is_refused_at_start(tmp_path):
    engine, recorder, *_ = build(tmp_path, [action_step(action="nope")], {})
    with pytest.raises(RunError, match="No action has the id 'nope'"):
        engine.start(None, "t")
    assert recorder.ref is None  # nothing was started, so no run folder
    engine, recorder, *_ = build(tmp_path / "two", [action_step()], {"act": {"kind": "action", "argv": [PY, "{nope}"]}})
    with pytest.raises(RunError, match="Unknown placeholder"):
        engine.start(None, "t")


def test_the_timeout_marks_the_step_timeout_and_offers_redo(tmp_path):
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step()],
        {"act": {"kind": "action", "timeout_s": 1, "argv": [PY, str(BIN / "sleeper.py"), str(tmp_path / "pid")]}},
    )
    engine.start(None, "t")
    view = settle(engine, lambda view: view["current"]["status"] == "timeout")
    assert view["current"]["action"]["message"] == "Timed out after 1 s"
    press(engine, "redo")
    assert current(engine)["attempt"] == 2
    settle(engine, lambda view: view["current"]["status"] in ("timeout", "failed"))
    assert saved_steps(store, recorder)["a#1"]["status"] == "timeout"


def test_stop_action_kills_it_and_marks_the_step_failed_stopped_by_you_with_redo_offered(tmp_path):
    pidfile = tmp_path / "pid"
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step(), prompt("after")],
        {"act": {"kind": "action", "argv": [PY, str(BIN / "sleeper.py"), str(pidfile)]}},
    )
    engine.start(None, "t")
    assert current(engine)["action"]["status"] == "running"
    for verb in ("skip", "redo"):  # greyed on the page and refused here
        with pytest.raises(RunError, match="Stop the action first"):
            press(engine, verb)
    deadline = time.monotonic() + 15
    while not pidfile.exists() and time.monotonic() < deadline:  # the command has started its child
        time.sleep(0.02)
    press(engine, "stop")
    assert current(engine)["action"]["stopping"] is True
    view = settle(engine, lambda view: view["current"]["status"] == "failed")
    assert view["current"]["action"]["message"] == "stopped by you"
    assert view["current"]["action"]["status"] == "stopped"
    child = int(pidfile.read_text(encoding="ascii"))
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and Path(f"/proc/{child}").exists():
        if Path(f"/proc/{child}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()[0] == "Z":
            break
        time.sleep(0.02)
    assert not Path(f"/proc/{child}").exists() or "Z" in Path(f"/proc/{child}/stat").read_text(encoding="ascii")
    with pytest.raises(RunError, match="Nothing is running"):
        press(engine, "stop")
    press(engine, "redo")
    assert current(engine)["attempt"] == 2


def test_abort_kills_a_running_action_and_the_record_says_aborted(tmp_path):
    pidfile = tmp_path / "pid"
    engine, recorder, clock, hub, store = build(
        tmp_path,
        [action_step()],
        {"act": {"kind": "action", "argv": [PY, str(BIN / "sleeper.py"), str(pidfile)]}},
    )
    engine.start(None, "t")
    assert current(engine)["action"]["status"] == "running"
    engine.abort("radio fell off the bench")
    assert engine.view()["state"] == "ended"
    record = saved_steps(store, recorder)["a#1"]
    assert record["status"] == "aborted" and record["action"]["status"] == "aborted"
    deadline = time.monotonic() + 10
    while engine.test_lane.running() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert engine.test_lane.running() is None
    assert saved_steps(store, recorder)["a#1"]["action"]["status"] == "aborted"


def test_a_second_command_while_the_lane_is_busy_is_refused_with_409_and_go_retries(tmp_path):
    engine, recorder, clock, hub, store = build(tmp_path, [action_step()], {"act": {"kind": "action", "argv": lines()}})
    box: list = []
    engine.test_lane.start(
        Job(
            "other#1",
            "x/y",
            lines(100, 0.05),
            tmp_path,
            ENV,
            [],
            30,
            tmp_path / "other.log",
            box.append,
        )
    )
    engine.start(None, "t")
    shown = current(engine)["action"]
    assert shown["status"] == "waiting" and "Another command is still running" in shown["message"]
    with pytest.raises(RunError) as busy:
        press(engine, "go")
    assert busy.value.status == 409
    engine.test_lane.cancel("stopped")
    deadline = time.monotonic() + 5
    while engine.test_lane.running() and time.monotonic() < deadline:
        time.sleep(0.02)
    press(engine, "go")
    settle(engine, lambda view: view["state"] != "running")


def test_the_last_run_of_a_step_sets_the_clock_scale(tmp_path):
    steps = [action_step()]
    actions = {"act": {"kind": "action", "argv": lines(3, 0.1)}}
    engine, recorder, clock, hub, store = build(tmp_path, steps, actions)
    engine.start(None, "t")
    assert current(engine)["action"]["track_s"] is None  # never run before
    settle(engine, lambda view: view["state"] != "running")
    first = saved_steps(store, recorder)["a#1"]["action"]
    assert first["status"] == "ok"
    # The clock under test is fake, so the recorded duration is 0 and cannot be a scale: no scale is not 0 s.
    store.modify(
        recorder.ref,
        lambda record: record["steps"][0]["action"].update(started=100.0, ended=139.6),
    )
    engine._run = None
    engine._bind = (None, (), ())
    engine._durations.clear()  # as after a restart: read from the folders again
    clock.advance(10)
    engine.start(None, "t")
    assert current(engine)["action"]["track_s"] == 39.6


def test_the_dm32_timeline_runs_end_to_end_and_the_recording_covers_the_send(tmp_path):
    folder = tmp_path / "dm32"
    shutil.copytree(FIXTURES / "dm32-m17-rx", folder)
    manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    actions = manifest["actions"]
    actions["link-up"]["argv"] = [PY, "-c", "pass"]
    actions["tty-present"]["argv"] = ["test", "-e", "{project_dir}/project.json"]
    actions["send6"].update(cwd="{project_dir}", argv=[*lines(6, 0.1, "over"), "{variant}"], timeout_s=30)
    actions["pull"].update(argv=[*lines(1, 0, "{run_dir}/pull/{variant}")])
    actions["rx-chain"].update(argv=[*lines(1, 0, "{run_dir}/rx_chain/{variant}")])
    (folder / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    project = load_project(folder)

    store = RunStore(tmp_path / "data", 10**12)
    store.root.mkdir(parents=True)
    recorder = FakeRecorder(store, project)
    clock = FakeClock()
    lane = ActionLane(FakeHub(), grace_s=0.4)
    engine = RunEngine(
        recorder, FakeHub(), store, clock=clock, ticker=False, lane=lane, env={**ENV, "LAB_SRC": "lab-secret"}
    )
    recorder.engine = engine
    try:
        ref = engine.start(None, "rxa")
        press(engine, "choose", {"variant": "A3-RF"})
        settle(engine, lambda view: view["current"]["step_id"] == "chan")  # both checks passed on their own
        for _ in ("chan", "var"):
            press(engine, "next")
        assert current(engine)["step_id"] == "flash" and not recorder.began  # the checks ran before recording
        press(engine, "next")
        assert current(engine)["step_id"] == "boot"
        assert recorder.began and engine.view()["recording"]["window_state"] == "recording"  # from boot
        press(engine, "start-timer")
        clock.advance(8)
        press(engine, "next")
        press(engine, "next")  # rx-start
        send = current(engine)
        assert send["step_id"] == "send" and send["block"] == "action" and send["cue_s"] == 5
        assert send["cue_text"] == "press OK" and send["action"]["status"] == "running"
        assert send["action"]["argv"][-1] == "A3-RF"
        assert recorder.recording and engine.view()["recording"]["window_state"] == "recording"  # recording the send
        settle(engine, lambda view: view["current"]["step_id"] == "back")
        assert engine.output("send#1")["lines"][0] == "over 1" and len(engine.output("send#1")["lines"]) == 6
        assert recorder.recording  # still going: it stops 5 s after `back` opens
        clock.advance(5)
        engine.tick()
        assert not recorder.recording
        press(engine, "next")  # back
        press(engine, "next")  # usb
        settle(engine, lambda view: view["current"]["step_id"] == "pull" or view["current"]["step_id"] == "res")
        settle(engine, lambda view: view["current"]["step_id"] == "res")
        assert engine.output("pull#1")["lines"] == [f"{ref.dir}/pull/A3-RF 1"]
        press(engine, "input", {"values": {"halves": 4, "irq": 0, "badid": 0, "refused": 0, "restore": "ok"}})
        settle(engine, lambda view: view["state"] == "ended")
    finally:
        lane.shutdown()
    record = store.read(ref)
    status = {item["step_id"]: item["status"] for item in record["steps"]}
    assert set(status.values()) == {"done"}
    assert "lab-secret" not in json.dumps(record)


def test_the_demo_project_has_a_check_that_fails_for_radio_b_and_a_pretend_send():
    demo = next(item for item in builtin_projects(include_demo=True) if item.id == "demo")
    assert set(demo.timelines) == {"demo", "demo-actions", "demo-results", "demo-screens"}
    assert validate_project(demo.dir).errors == []
    ok = demo.dir / "files" / "ok.py"
    assert subprocess.run([PY, str(ok), "A"], capture_output=True, check=False).returncode == 0
    failed = subprocess.run([PY, str(ok), "B"], capture_output=True, text=True, check=False)
    assert failed.returncode == 1 and "not paired" in failed.stdout
    assert "--overs" in (demo.dir / "files" / "fake_send.py").read_text(encoding="utf-8")


def test_a_shell_command_still_runs_but_the_card_says_it_runs_a_shell(tmp_path):
    engine, *_ = build(tmp_path, [action_step()], {"act": {"kind": "action", "argv": ["sh", "-c", "echo hi"]}})
    engine.start(None, "t")
    assert current(engine)["action"]["shell"] is True
    settle(engine, lambda view: view["state"] != "running")
    assert engine.output("a#1")["lines"] == ["hi"]
    other, *_ = build(tmp_path / "two", [action_step()], {"act": {"kind": "action", "argv": lines()}})
    other.start(None, "t")
    assert current(other)["action"]["shell"] is False


def test_only_an_action_reads_the_last_duration_and_a_check_has_none(tmp_path):
    gate = tmp_path / "gate"
    # The action waits for the test: a fast one can start and finish inside one tick, and `a` is never seen current.
    hold = [
        PY,
        "-c",
        "import pathlib,sys,time\nwhile not pathlib.Path(sys.argv[1]).exists(): time.sleep(0.01)",
        str(gate),
    ]
    engine, *_ = build(
        tmp_path,
        [check_step(), action_step()],
        {"probe": {"kind": "check", "argv": [PY, "-c", "pass"]}, "act": {"kind": "action", "argv": hold}},
    )
    engine.start(None, "t")
    assert engine._durations == {}  # a check never looked
    settle(engine, lambda view: view["current"]["step_id"] == "a")
    assert current(engine)["action"]["track_s"] is None
    assert list(engine._durations) == [("rig", "t")]
    gate.touch()
    settle(engine, lambda view: view["state"] != "running")
    assert engine._durations[("rig", "t")]["a"] > 0  # kept up to date when the action finished


# -- an action that writes results ------------------------------------------------------------------------------------


class RecordingAnalysis:
    """Stands in for the analysis lane: remembers what the engine asked of it."""

    def __init__(self):
        self.asked: list[str] = []

    def request(self, ref, **kw):
        self.asked.append("request")

    def retest(self, ref):
        self.asked.append("retest")

    def is_busy(self, ref):
        return False


def results_action(*extra):
    return {
        "kind": "action",
        "argv": [PY, str(BIN / "fake_rx_chain.py"), "--out", "{run_dir}/results/rx_chain.json", *extra],
        "results": {"name": "rx_chain", "path": "{run_dir}/results/rx_chain.json"},
    }


def test_a_results_action_records_where_it_writes_and_asks_for_a_new_revision_when_it_exits(tmp_path):
    analysis = RecordingAnalysis()
    engine, recorder, clock, hub, store = build(
        tmp_path, [action_step("rxchain", "rx"), prompt("next")], {"rx": results_action()}, analysis=analysis
    )
    ref = engine.start(None, "t")
    store.modify(ref, lambda record: record.update(analysis={"current_rev": 1}))  # an earlier revision exists
    recorder.recording = False  # the capture is over: a revision can be made
    started = current(engine)["action"]
    assert started["results"] == {"name": "rx_chain", "path": str(ref.dir / "results" / "rx_chain.json")}
    settle(engine, lambda view: view["current"]["step_id"] == "next")
    assert analysis.asked == ["retest"]
    saved = saved_steps(store, recorder)["rxchain#1"]["action"]
    assert saved["status"] == "ok" and saved["exit"] == 0
    assert saved["results"]["name"] == "rx_chain" and (ref.dir / "results" / "rx_chain.json").is_file()


def test_a_results_action_that_fails_still_asks_so_the_card_can_say_why(tmp_path):
    analysis = RecordingAnalysis()
    engine, recorder, *_ = build(
        tmp_path,
        [action_step("rxchain", "rx"), prompt("next")],
        {"rx": results_action("--mode", "fail")},
        analysis=analysis,
    )
    ref = engine.start(None, "t")
    recorder.recording = False
    engine.store.modify(ref, lambda record: record.update(analysis={"current_rev": 1}))
    settle(engine, lambda view: view["current"]["action"]["status"] == "failed")
    assert analysis.asked == ["retest"]


def test_a_plain_action_does_not_ask_for_a_new_revision(tmp_path):
    analysis = RecordingAnalysis()
    engine, *_ = build(
        tmp_path,
        [action_step(), prompt("next")],
        {"act": {"kind": "action", "argv": [PY, "-c", "pass"]}},
        analysis=analysis,
    )
    engine.start(None, "t")
    settle(engine, lambda view: view["current"]["step_id"] == "next")
    assert analysis.asked == []
