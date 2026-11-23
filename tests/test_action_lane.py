"""The action lane: one process at a time, streamed, redacted, killed as a group."""

import os
import sys
import time
from pathlib import Path

import pytest

from workbench.server.action_lane import ActionLane, Job, LaneBusy

BIN = Path(__file__).parent / "fixtures" / "bin"


class Hub:
    def __init__(self):
        self.messages: list[dict] = []

    def publish(self, kind, payload):
        assert kind == "job"
        self.messages.append(payload)

    def publish_state(self, part, value):
        pass


class Jobs:
    def __init__(self):
        self.parts: list[dict] = []

    def set(self, lane, body):
        assert lane == "action"
        self.parts.append(body)


def job(tmp_path, *args, uid="step#1", timeout=30, secrets=(), env=None, exits=None):
    box = exits if exits is not None else []
    return Job(
        uid=uid,
        run="proj/run-1",
        argv=[sys.executable, *map(str, args)],
        cwd=tmp_path,
        env={"PATH": os.defpath, "PYTHONUNBUFFERED": "1", **(env or {})},
        secrets=list(secrets),
        timeout_s=timeout,
        log=tmp_path / "actions" / f"{uid}.log",
        on_exit=box.append,
    )


def wait(box, seconds=15):
    deadline = time.monotonic() + seconds
    while not box and time.monotonic() < deadline:
        time.sleep(0.01)
    assert box, "the command did not finish"
    return box[0]


@pytest.fixture
def lane():
    hub, jobs = Hub(), Jobs()
    made = ActionLane(hub, jobs, grace_s=0.4)
    made.test_hub, made.test_jobs = hub, jobs
    yield made
    made.shutdown()


def test_lines_stream_in_batches_with_their_numbers_and_the_log_keeps_them_all(lane, tmp_path):
    exits: list = []
    lane.start(job(tmp_path, BIN / "lines.py", 6, 0.1, exits=exits))
    outcome = wait(exits)
    assert outcome.status == "ok" and outcome.exit == 0
    messages = lane.test_hub.messages
    lines = [line for message in messages for line in message["lines"]]
    assert lines == [f"line {n}" for n in range(1, 7)]
    starts = [message["from_line"] for message in messages if message["lines"]]
    assert starts == sorted(starts) and starts[0] == 0
    assert 1 < len(messages) < 8  # batched, not one message per line and not all at the end
    assert messages[-1]["exit"] == 0 and messages[-1]["status"] == "ok" and messages[-1]["step"] == "step#1"
    assert (tmp_path / "actions" / "step#1.log").read_text(encoding="utf-8") == "".join(f"{line}\n" for line in lines)
    assert lane.tail("step#1") == {"lines": lines, "from_line": 0, "exit": 0, "running": False}
    states = lane.test_jobs.parts
    assert states[0]["running"] is True and states[-1]["running"] is False and states[-1]["exit"] == 0


def test_the_ring_keeps_the_last_200_lines(lane, tmp_path):
    exits: list = []
    lane.start(job(tmp_path, BIN / "lines.py", 450, 0, exits=exits))
    wait(exits)
    tail = lane.tail("step#1")
    assert len(tail["lines"]) == 200 and tail["lines"][-1] == "line 450" and tail["from_line"] == 250
    assert len((tmp_path / "actions" / "step#1.log").read_text(encoding="utf-8").splitlines()) == 450


def test_stderr_is_merged_and_a_non_zero_exit_is_failed(lane, tmp_path):
    exits: list = []
    lane.start(job(tmp_path, BIN / "exit3.py", exits=exits))
    outcome = wait(exits)
    assert (outcome.status, outcome.exit) == ("failed", 3)
    assert outcome.tail == ("about to fail", "boom")


def test_a_second_command_while_one_runs_is_refused(lane, tmp_path):
    exits: list = []
    lane.start(job(tmp_path, BIN / "lines.py", 50, 0.1, exits=exits))
    with pytest.raises(LaneBusy):
        lane.start(job(tmp_path, BIN / "lines.py", 1, 0, uid="other#1"))
    assert lane.running() == "step#1"
    lane.cancel("stopped")
    wait(exits)
    assert lane.running() is None
    again: list = []
    lane.start(job(tmp_path, BIN / "lines.py", 1, 0, uid="other#1", exits=again))  # free again
    wait(again)


def test_a_secret_never_reaches_a_line_a_message_or_the_log(lane, tmp_path):
    exits: list = []
    lane.start(
        job(
            tmp_path,
            BIN / "printenv.py",
            "LAB_SRC",
            env={"LAB_SRC": "hunter2-value"},
            secrets=["hunter2-value"],
            exits=exits,
        )
    )
    outcome = wait(exits)
    assert outcome.status == "ok"
    seen = [line for message in lane.test_hub.messages for line in message["lines"]]
    assert "LAB_SRC=***" in seen
    everything = repr(lane.test_hub.messages) + repr(lane.test_jobs.parts) + repr(outcome)
    everything += (tmp_path / "actions" / "step#1.log").read_text(encoding="utf-8") + repr(lane.tail("step#1"))
    assert "hunter2-value" not in everything


def test_the_child_sees_only_the_environment_it_was_given(lane, tmp_path, monkeypatch):
    monkeypatch.setenv("SERVER_ONLY_SECRET", "nope")
    exits: list = []
    lane.start(job(tmp_path, BIN / "printenv.py", "SERVER_ONLY_SECRET", exits=exits))
    wait(exits)
    lines = lane.tail("step#1")["lines"]
    assert lines[0] == "SERVER_ONLY_SECRET=<unset>"
    assert "SERVER_ONLY_SECRET" not in lines[1]


def test_the_timeout_kills_the_whole_group_the_child_of_the_child_too(lane, tmp_path):
    pidfile = tmp_path / "child.pid"
    exits: list = []
    started = time.monotonic()
    lane.start(job(tmp_path, BIN / "sleeper.py", pidfile, timeout=0.6, exits=exits))
    outcome = wait(exits)
    assert outcome.status == "timeout"
    assert time.monotonic() - started < 10
    child = int(pidfile.read_text(encoding="ascii"))
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and _alive(child):
        time.sleep(0.02)
    assert not _alive(child)


def test_cancel_kills_the_group_and_reports_why(lane, tmp_path):
    pidfile = tmp_path / "child.pid"
    exits: list = []
    lane.start(job(tmp_path, BIN / "sleeper.py", pidfile, exits=exits))
    deadline = time.monotonic() + 5
    while not pidfile.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert lane.cancel("stopped") is True
    assert lane.cancel("stopped") is False  # already being stopped
    outcome = wait(exits)
    assert outcome.status == "stopped"
    child = int(pidfile.read_text(encoding="ascii"))
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and _alive(child):
        time.sleep(0.02)
    assert not _alive(child)


def test_a_command_that_ignores_sigterm_is_killed_after_the_grace_period(lane, tmp_path):
    exits: list = []
    lane.start(job(tmp_path, BIN / "stubborn.py", exits=exits))
    time.sleep(0.3)
    started = time.monotonic()
    lane.cancel("aborted")
    outcome = wait(exits)
    assert outcome.status == "aborted" and outcome.exit == -9
    assert 0.3 < time.monotonic() - started < 5


def test_a_command_that_cannot_start_is_an_error_not_a_crash(lane, tmp_path):
    exits: list = []
    broken = job(tmp_path, "unused", exits=exits)
    broken.argv = [str(tmp_path / "missing-program")]
    lane.start(broken)
    outcome = wait(exits)
    assert outcome.status == "error" and "Could not start" in outcome.error
    assert lane.running() is None


def test_a_failing_exit_callback_does_not_leave_the_lane_stuck(lane, tmp_path):
    def bad(outcome):
        raise RuntimeError("callback bug")

    first = job(tmp_path, BIN / "lines.py", 1, 0)
    first.on_exit = bad
    lane.start(first)
    deadline = time.monotonic() + 5
    while lane.running() and time.monotonic() < deadline:
        time.sleep(0.01)
    exits: list = []
    lane.start(job(tmp_path, BIN / "lines.py", 1, 0, uid="b#1", exits=exits))
    wait(exits)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie is not alive
        return Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False
