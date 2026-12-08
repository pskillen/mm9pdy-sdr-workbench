import json
import threading

import pytest
from run_helpers import make_engine, prompt

from workbench.analysis.bind import bind_keyup
from workbench.run.engine import RunError
from workbench.run.steps import fill

DM32_STEPS = [
    prompt("flash"),
    {"id": "boot", "block": "timer", "text": "Boot", "seconds": 8},
    prompt("send"),
    prompt("back"),
    prompt("usb"),
    {"id": "res", "block": "input", "text": "Results", "bind": "run", "fields": [{"name": "halves", "type": "int"}]},
    {"id": "an", "block": "analyse", "text": "Analyse"},
]
DM32_WINDOW = {"from": "boot", "to": "back", "stop_after_s": 5, "max_s": 300}


def current(engine):
    return engine.view()["current"]


def press(engine, verb="next", body=None):
    return engine.command(current(engine)["uid"], verb, body)


def saved(store, recorder):
    return store.read(recorder.ref)


def test_prompt_timer_input_set_tags_and_analyse_walk(tmp_path):
    steps = [
        {"id": "ra", "block": "set-tags", "text": "Radio A", "tags": {"radio": "A"}},
        prompt("go", expect={"keyups": 1}),
        {"id": "wait", "block": "timer", "text": "Wait", "seconds": 5},
        {"id": "pick", "block": "set-tags", "text": "Who", "choose": {"radio": ["A", "B"]}},
        {
            "id": "ask",
            "block": "input",
            "text": "What?",
            "bind": "run",
            "fields": [{"name": "rx", "type": "choice", "options": ["Good", "Bad"]}],
        },
        {"id": "an", "block": "analyse", "text": "Analyse"},
    ]
    engine, recorder, clock, hub, store = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    view = hub.parts["run"]
    assert view["total"] == 6 and view["index"] == 0 and view["state"] == "running"
    assert view["current"]["uid"] == "ra#1" and view["current"]["block"] == "set-tags"
    assert [item["step_id"] for item in view["up_next"]] == ["go", "wait", "pick"]
    assert recorder.began and view["recording"]["window_state"] == "recording"

    press(engine)  # set-tags (prompt-style): Next applies the tags
    assert hub.parts["run"]["tags"] == {"radio": "A"} and current(engine)["step_id"] == "go"
    assert current(engine)["expect"] == {"keyups": 1}
    press(engine)
    assert current(engine)["step_id"] == "wait" and current(engine)["timer_end"] is None
    press(engine, "start-timer")
    assert current(engine)["timer_end"] == clock.now + 5
    clock.advance(5)
    press(engine)
    assert current(engine)["step_id"] == "pick" and current(engine)["choose"] == {"radio": ["A", "B"]}
    press(engine, "choose", {"radio": "B"})
    assert engine.view()["tags"] == {"radio": "B"} and current(engine)["step_id"] == "ask"
    press(engine, "input", {"values": {"rx": "Good"}})
    final = engine.view()
    assert final["state"] == "ended" and final["ended"] == {"kind": "completed"} and final["current"] is None

    record = store.read(ref)
    assert [(s["uid"], s["status"]) for s in record["steps"]] == [
        ("ra#1", "done"),
        ("go#1", "done"),
        ("wait#1", "done"),
        ("pick#1", "done"),
        ("ask#1", "done"),
        ("an#1", "done"),
    ]
    assert record["kind"] == "timeline" and record["timeline"]["id"] == "t"
    assert record["inputs"][0]["step_uid"] == "ask#1" and record["inputs"][0]["bind"] == "run"
    assert record["inputs"][0]["t"] is None and record["inputs"][0]["values"] == {"rx": "Good"}
    assert [e["source"] for e in record["tags_timeline"]] == ["ra#1", "pick#1"]
    assert recorder.stopped == 1  # window "to: end": recording stops when the last step is done


def test_a_silent_set_tags_applies_and_moves_on_with_no_click(tmp_path):
    steps = [{"id": "k", "block": "set-tags", "text": "Voice", "silent": True, "tags": {"kind": "voice"}}, prompt("go")]
    engine, *_ = make_engine(tmp_path, steps)
    engine.start(None, "t")
    assert current(engine)["step_id"] == "go" and engine.view()["tags"] == {"kind": "voice"}


def test_choose_refuses_a_value_the_step_does_not_list(tmp_path):
    steps = [{"id": "pick", "block": "set-tags", "text": "Who", "choose": {"radio": ["A", "B"]}}, prompt("go")]
    engine, *_ = make_engine(tmp_path, steps)
    engine.start(None, "t")
    with pytest.raises(RunError) as bad:
        press(engine, "choose", {"radio": "C"})
    assert bad.value.status == 400 and "radio" in bad.value.fields
    with pytest.raises(RunError) as missing:
        press(engine, "choose", {})
    assert missing.value.status == 400
    with pytest.raises(RunError) as extra:
        press(engine, "choose", {"radio": "A", "kind": "voice"})
    assert extra.value.fields == {"kind": "There is no such tag to choose"}
    assert current(engine)["step_id"] == "pick"  # nothing moved


def test_the_timer_refuses_next_until_the_countdown_ends(tmp_path):
    engine, _, clock, *_ = make_engine(
        tmp_path, [{"id": "t5", "block": "timer", "text": "W", "seconds": 5}, prompt("go")]
    )
    engine.start(None, "t")
    with pytest.raises(RunError) as early:
        press(engine)
    assert early.value.status == 409
    press(engine, "start-timer")
    with pytest.raises(RunError) as second:
        press(engine, "start-timer")
    assert second.value.status == 409
    clock.advance(4.9)
    with pytest.raises(RunError) as soon:
        press(engine)
    assert soon.value.status == 409
    clock.advance(0.2)
    press(engine)
    assert current(engine)["step_id"] == "go"


def test_an_auto_start_timer_counts_down_from_when_it_becomes_active_and_again_on_redo(tmp_path):
    wait = {"id": "w", "block": "timer", "text": "W", "seconds": 5, "auto_start": True}
    engine, _, clock, *_ = make_engine(tmp_path, [prompt("a"), wait, prompt("b")])
    engine.start(None, "t")
    clock.advance(3)
    press(engine)
    assert current(engine)["timer_end"] == clock.now + 5
    with pytest.raises(RunError, match="already running"):
        press(engine, "start-timer")
    clock.advance(4.9)
    with pytest.raises(RunError, match="Wait for the timer"):
        press(engine)
    press(engine, "redo")
    assert current(engine)["uid"] == "w#2" and current(engine)["timer_end"] == clock.now + 5
    clock.advance(5)
    press(engine)
    assert current(engine)["step_id"] == "b"


def test_an_auto_start_timer_as_the_first_step_starts_with_the_run(tmp_path):
    wait = {"id": "w", "block": "timer", "text": "W", "seconds": 2, "auto_start": True}
    engine, _, clock, *_ = make_engine(tmp_path, [wait, prompt("b")])
    engine.start(None, "t")
    assert current(engine)["timer_end"] == clock.now + 2


def auto_timer(seconds=5, **extra):
    return {"id": "w", "block": "timer", "text": "W", "seconds": seconds, "auto_advance": True, **extra}


def test_an_auto_advance_timer_moves_on_at_zero_and_not_before(tmp_path):
    engine, _, clock, *_ = make_engine(tmp_path, [auto_timer(auto_start=True), prompt("b")])
    engine.start(None, "t")
    assert current(engine)["auto_advance"] is True and current(engine)["advance_held"] is None
    clock.advance(4.9)
    engine.tick()
    assert current(engine)["step_id"] == "w"
    clock.advance(0.1)
    engine.tick()
    assert current(engine)["step_id"] == "b"
    assert [step["status"] for step in engine.snapshot()["steps"]] == ["done", "active"]


def test_an_auto_advance_timer_without_auto_start_waits_for_start(tmp_path):
    engine, _, clock, *_ = make_engine(tmp_path, [auto_timer(), prompt("b")])
    engine.start(None, "t")
    clock.advance(60)
    engine.tick()
    assert current(engine)["step_id"] == "w"
    press(engine, "start-timer")
    clock.advance(5)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_hold_stops_an_auto_advance_timer_and_next_is_still_needed_at_zero(tmp_path):
    engine, _, clock, hub, _ = make_engine(tmp_path, [auto_timer(auto_start=True), prompt("b")])
    engine.start(None, "t")
    press(engine, "hold")
    assert hub.parts["run"]["current"]["advance_held"] == "owner"
    with pytest.raises(RunError, match="already held"):
        press(engine, "hold")
    clock.advance(10)
    engine.tick()
    assert current(engine)["step_id"] == "w"
    assert engine.snapshot()["steps"][0]["advance_held"] == "owner"
    press(engine)
    assert current(engine)["step_id"] == "b"


def test_redo_arms_the_auto_advance_again_after_a_hold(tmp_path):
    engine, _, clock, *_ = make_engine(tmp_path, [auto_timer(auto_start=True), prompt("b")])
    engine.start(None, "t")
    press(engine, "hold")
    clock.advance(2)
    press(engine, "redo")
    assert current(engine)["uid"] == "w#2" and current(engine)["advance_held"] is None
    clock.advance(4.9)
    engine.tick()
    assert current(engine)["uid"] == "w#2"
    clock.advance(0.1)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_hold_is_refused_on_a_step_that_does_not_move_on_by_itself(tmp_path):
    engine, *_ = make_engine(tmp_path, [{"id": "w", "block": "timer", "text": "W", "seconds": 5}, prompt("b")])
    engine.start(None, "t")
    with pytest.raises(RunError, match="does not move on by itself") as refused:
        press(engine, "hold")
    assert refused.value.status == 409


def test_an_auto_advance_timer_as_the_last_step_completes_the_run(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [prompt("a"), auto_timer(1, auto_start=True)])
    engine.start(None, "t")
    press(engine)
    clock.advance(1)
    engine.tick()
    assert engine.view()["state"] == "ended" and engine.view()["ended"] == {"kind": "completed"}
    assert recorder.stopped == 1


def test_an_auto_advance_timer_at_zero_waits_while_the_radio_is_keyed(tmp_path):
    engine, recorder, clock, hub, _ = make_engine(tmp_path, [auto_timer(auto_start=True), prompt("b")])
    engine.start(None, "t")
    recorder.on_air = True  # keyed during the timer, which is no reason to stop the countdown
    clock.advance(4)
    engine.tick()
    assert current(engine)["advance_paused"] is False
    clock.advance(30)
    engine.tick()
    assert current(engine)["step_id"] == "w" and hub.parts["run"]["current"]["advance_paused"] is True
    engine.tick()
    assert current(engine)["step_id"] == "w"
    recorder.on_air = False
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_hold_on_a_timer_paused_by_a_keyed_radio_clears_the_pause(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_timer(auto_start=True), prompt("b")])
    engine.start(None, "t")
    recorder.on_air = True
    clock.advance(5)
    engine.tick()
    press(engine, "hold")
    assert current(engine)["advance_held"] == "owner" and current(engine)["advance_paused"] is False
    recorder.on_air = False
    engine.tick()
    assert current(engine)["step_id"] == "w"


def auto_prompt(keyups=1, **extra):
    return prompt("send", expect={"keyups": keyups}, auto_advance=True, **extra)


def heard(recorder, uid, n=1):
    """`n` live key-ups that started during step attempt `uid` have ended."""
    for _ in range(n):
        t0 = len(recorder.keyups) * 2.0
        recorder.keyups.append({"live_id": len(recorder.keyups) + 1, "t0": t0, "t1": t0 + 1, "step": uid})


def test_a_key_up_prompt_moves_on_after_the_delay_once_the_expected_count_is_heard(tmp_path):
    engine, recorder, clock, hub, _ = make_engine(tmp_path, [auto_prompt(2), prompt("b")])
    engine.start(None, "t")
    engine.tick()
    assert current(engine)["advance_at"] is None and current(engine)["advance_after_s"] == 2
    heard(recorder, "send#1")
    clock.advance(5)
    engine.tick()
    assert current(engine)["advance_at"] is None  # 1 of 2: not armed
    recorder.keyups.append({"live_id": 9, "t0": 50, "t1": 51, "step": "other#1"})  # another step's key-up
    engine.tick()
    assert current(engine)["advance_at"] is None
    heard(recorder, "send#1")
    engine.tick()
    assert hub.parts["run"]["current"]["advance_at"] == clock.now + 2  # 2 of 2: the delay starts now
    clock.advance(1.9)
    engine.tick()
    assert current(engine)["step_id"] == "send"
    clock.advance(0.1)
    engine.tick()
    assert current(engine)["step_id"] == "b"
    assert engine.snapshot()["steps"][0]["status"] == "done"


def test_more_key_ups_than_expected_cancel_the_advance_until_next_or_redo(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    engine.tick()
    assert current(engine)["advance_at"] == clock.now + 2
    clock.advance(1)
    heard(recorder, "send#1")  # a second key-up within the delay
    engine.tick()
    assert current(engine)["advance_held"] == "over" and current(engine)["advance_at"] is None
    clock.advance(10)
    engine.tick()
    assert current(engine)["step_id"] == "send"
    with pytest.raises(RunError, match="already held"):
        press(engine, "hold")
    press(engine, "redo")  # a fresh attempt counts from zero and is armed again
    assert current(engine)["uid"] == "send#2" and current(engine)["advance_held"] is None
    heard(recorder, "send#2")
    engine.tick()
    clock.advance(2)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_two_key_ups_heard_in_one_tick_for_an_expected_one_cancel_at_once(tmp_path):
    engine, recorder, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1", 2)
    engine.tick()
    assert current(engine)["advance_held"] == "over"


def test_the_delay_pauses_while_the_radio_is_keyed_and_never_fires_then(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    engine.tick()
    clock.advance(1.5)
    recorder.on_air = True  # keyed again, 0.5 s before the advance
    engine.tick()
    assert current(engine)["advance_at"] is None and current(engine)["advance_left"] == pytest.approx(0.5)
    clock.advance(30)
    engine.tick()
    assert current(engine)["step_id"] == "send"  # never while keyed
    recorder.on_air = False  # a blip too short to be a key-up: the count is still 1
    engine.tick()
    assert current(engine)["advance_at"] == pytest.approx(clock.now + 0.5)
    clock.advance(0.5)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_keyed_when_the_count_is_reached_waits_for_the_radio_before_the_delay(tmp_path):
    engine, recorder, *_ = make_engine(tmp_path, [auto_prompt(1, advance_after_s=0), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    recorder.on_air = True
    engine.tick()
    assert current(engine)["step_id"] == "send" and current(engine)["advance_left"] == 0
    recorder.on_air = False
    engine.tick()
    assert current(engine)["step_id"] == "b"  # a zero delay moves on as soon as the radio is quiet


def test_a_key_up_closing_as_the_radio_goes_quiet_is_counted_before_a_zero_delay_moves_on(tmp_path):
    engine, recorder, *_ = make_engine(tmp_path, [auto_prompt(1, advance_after_s=0), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    recorder.on_air = True
    engine.tick()

    def closes():  # the extra key-up is published just as the radio is read as quiet
        heard(recorder, "send#1")
        recorder.live_on_air = lambda run=None: False
        return False

    recorder.live_on_air = lambda run=None: closes()
    engine.tick()
    assert current(engine)["step_id"] == "send" and current(engine)["advance_held"] == "over"


def test_recording_stopped_mid_delay_resumes_on_the_last_count_heard(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    recorder.on_air = True
    engine.tick()
    assert current(engine)["advance_left"] == 2
    recorder.on_air = False  # the recording stopped: the tail is not keyed, and the last live key-ups are kept
    engine.tick()
    assert current(engine)["advance_at"] == pytest.approx(clock.now + 2)
    clock.advance(2)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_recording_stopped_mid_delay_with_no_live_key_ups_left_does_not_move_on(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    recorder.on_air = True
    engine.tick()
    recorder.on_air = False
    recorder.keyups.clear()  # the live list is gone, so the count is below the expected one
    engine.tick()
    clock.advance(10)
    engine.tick()
    assert current(engine)["step_id"] == "send" and current(engine)["advance_held"] is None


def test_a_key_up_that_ends_after_a_pause_is_an_over_count(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    engine.tick()
    recorder.on_air = True
    engine.tick()
    recorder.on_air = False
    heard(recorder, "send#1")
    engine.tick()
    clock.advance(10)
    engine.tick()
    assert current(engine)["step_id"] == "send" and current(engine)["advance_held"] == "over"


def test_hold_on_a_key_up_prompt_keeps_it_and_next_still_moves_on(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b"), prompt("c")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    engine.tick()
    press(engine, "hold")
    assert current(engine)["advance_held"] == "owner" and current(engine)["advance_at"] is None
    clock.advance(10)
    engine.tick()
    assert current(engine)["step_id"] == "send"
    press(engine)
    assert current(engine)["step_id"] == "b"


def test_next_during_the_delay_moves_on_once(tmp_path):
    engine, recorder, clock, *_ = make_engine(tmp_path, [auto_prompt(1), prompt("b"), prompt("c")])
    engine.start(None, "t")
    heard(recorder, "send#1")
    engine.tick()
    clock.advance(1)
    press(engine)
    assert current(engine)["step_id"] == "b"
    clock.advance(5)
    engine.tick()
    assert current(engine)["step_id"] == "b"


def test_a_command_for_a_step_that_is_not_active_is_a_409(tmp_path):
    engine, *_ = make_engine(tmp_path, [prompt("a"), prompt("b")])
    engine.start(None, "t")
    engine.command("a#1", "next")
    with pytest.raises(RunError) as old:
        engine.command("a#1", "next")  # the page is a step behind
    assert old.value.status == 409
    with pytest.raises(RunError) as future:
        engine.command("b#2", "next")
    assert future.value.status == 409
    with pytest.raises(RunError) as unsupported:
        engine.command("b#1", "choose", {"x": 1})
    assert unsupported.value.status == 409
    assert current(engine)["uid"] == "b#1"


def test_two_browsers_pressing_next_together_advance_once(tmp_path):
    engine, *_ = make_engine(tmp_path, [prompt(f"s{n}") for n in range(8)])
    engine.start(None, "t")
    for _round in range(6):
        uid = current(engine)["uid"]
        gate = threading.Barrier(8)
        outcomes = []

        def press_it(uid=uid, gate=gate, outcomes=outcomes):
            gate.wait()
            try:
                engine.command(uid, "next")
                outcomes.append("ok")
            except RunError as error:
                outcomes.append(error.status)

        threads = [threading.Thread(target=press_it) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert outcomes.count("ok") == 1 and outcomes.count(409) == 7
        assert current(engine)["uid"] != uid
    assert current(engine)["step_id"] == "s6"  # six presses, six steps, never seven


def test_skip_marks_the_step_skipped_and_the_tags_are_not_applied(tmp_path):
    steps = [{"id": "ra", "block": "set-tags", "text": "A", "tags": {"radio": "A"}}, prompt("go")]
    engine, _, _, _, store = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    press(engine, "skip")
    assert engine.view()["tags"] == {} and current(engine)["step_id"] == "go"
    assert store.read(ref)["steps"][0]["status"] == "skipped"


def test_redo_starts_the_next_attempt_and_sets_aside_the_keyups_of_the_old_one(tmp_path):
    engine, recorder, _, _, store = make_engine(tmp_path, [prompt("a"), prompt("b"), prompt("c")])
    ref = engine.start(None, "t")
    recorder.t = 2.0
    press(engine)  # a done at t=2
    recorder.t = 10.0
    press(engine, "redo")  # b attempt 1 lasted 2..10
    assert current(engine)["uid"] == "b#2" and current(engine)["attempt"] == 2
    record = store.read(ref)
    assert [(s["uid"], s["status"]) for s in record["steps"]] == [
        ("a#1", "done"),
        ("b#1", "overridden"),
        ("b#2", "active"),
        ("c#1", "pending"),
    ]
    assert record["superseded"] == [{"attempt_uid": "b#1", "t_from": 2.0, "t_to": 10.0}]

    # A key-up at 5 s started during the old attempt; one at 11 s during the new one.
    old = bind_keyup(record, 5.0, 6.0)
    new = bind_keyup(record, 11.0, 12.0)
    assert old["superseded"] is True and old["step"] == "b#1"
    assert new["superseded"] is False and new["step"] == "b#2"

    engine.restore(ref.project, ref.id, 5.0)  # one click puts it back
    record = store.read(ref)
    assert record["restored"] == [5.0] and bind_keyup(record, 5.0, 6.0)["superseded"] is False
    with pytest.raises(RunError) as outside:
        engine.restore(ref.project, ref.id, 11.0)
    assert outside.value.status == 400


def test_restore_works_on_a_finished_run_that_the_engine_no_longer_holds(tmp_path):
    engine, recorder, _, _, store = make_engine(tmp_path, [prompt("a")])
    ref = engine.start(None, "t")
    recorder.t = 3.0
    press(engine, "redo")
    recorder.t = 4.0
    press(engine)
    engine.discard_ended()  # the engine has let go of it
    engine.restore(ref.project, ref.id, 0.5)
    assert store.read(ref)["restored"] == [0.5]
    with pytest.raises(RunError) as nothing:
        engine.restore(ref.project, ref.id, 3.5)  # after the superseded span
    assert nothing.value.status == 400


def test_a_restore_tests_a_run_that_has_a_revision_again_and_analyses_one_that_has_none(tmp_path):
    class Lane:
        def __init__(self):
            self.calls = []

        def retest(self, ref):
            self.calls.append("retest")

        def request(self, ref, **kw):
            self.calls.append("request")

    lane = Lane()
    engine, recorder, _, _, store = make_engine(tmp_path, [prompt("a")], analysis=lane)
    ref = engine.start(None, "t")
    recorder.t = 3.0
    press(engine, "redo")
    recorder.t = 4.0
    press(engine)
    engine.discard_ended()
    (store.path(ref, "iq.u8")).write_bytes(b"\x80\x80" * 8)
    engine.restore(ref.project, ref.id, 0.5)
    assert lane.calls == ["request"]  # nothing analysed yet: a full analysis
    store.modify(ref, lambda record: record.update(analysis={"current_rev": 1}))
    engine.restore(ref.project, ref.id, 0.5)
    assert lane.calls[-1] == "retest"


def test_abort_needs_a_reason_sets_the_verdict_and_stops_recording(tmp_path):
    engine, recorder, _, hub, store = make_engine(tmp_path, [prompt("a"), prompt("b")])
    ref = engine.start(None, "t")
    store.modify(ref, lambda record: record.update(verdict={"computed": {"status": "pass"}, "override": None}))
    with pytest.raises(RunError) as blank:
        engine.abort("  ")
    assert blank.value.status == 400 and "reason" in blank.value.fields
    engine.abort("Radio fell off the bench")
    record = store.read(ref)
    assert record["verdict"] == {
        "computed": {"status": "pass"},
        "override": None,
        "aborted": "Radio fell off the bench",
    }
    assert record["steps"][0]["status"] == "aborted" and record["steps"][1]["status"] == "pending"
    assert recorder.stopped == 1
    assert hub.parts["run"]["state"] == "ended"
    assert hub.parts["run"]["ended"] == {"kind": "aborted", "reason": "Radio fell off the bench"}
    with pytest.raises(RunError) as again:
        engine.abort("twice")
    assert again.value.status == 409
    with pytest.raises(RunError):
        engine.command("a#1", "next")


def test_the_window_starts_at_the_from_step_and_stops_after_the_to_step(tmp_path):
    engine, recorder, clock, hub, store = make_engine(tmp_path, DM32_STEPS, recording=DM32_WINDOW)
    ref = engine.start(None, "t")
    assert not recorder.began and hub.parts["run"]["recording"]["window_state"] == "before"
    assert current(engine)["step_id"] == "flash" and store.read(ref)["steps"][0]["t_start"] is None
    press(engine)  # flash done: boot, the from step, opens
    assert recorder.began and hub.parts["run"]["recording"]["window_state"] == "recording"
    assert current(engine)["step_id"] == "boot"
    assert store.read(ref)["steps"][1]["t_start"] == 0.0

    recorder.t = 8.5
    press(engine, "start-timer")
    clock.advance(8)
    press(engine)
    press(engine)  # send done; back becomes active
    assert current(engine)["step_id"] == "back"
    recorder.t = 20.0
    assert recorder.stopped == 0
    assert hub.parts["run"]["recording"]["stop_at"] == clock.now + 5  # five seconds after back opened

    clock.advance(4.9)
    engine.tick()
    assert recorder.stopped == 0
    clock.advance(0.2)
    engine.tick()
    assert recorder.stopped == 1 and hub.parts["run"]["recording"]["window_state"] == "after"
    assert current(engine)["step_id"] == "back"  # the run goes on without a recording

    press(engine)  # back
    press(engine)  # usb
    press(engine, "input", {"values": {"halves": 4}})
    assert hub.parts["run"]["ended"] == {"kind": "completed"}
    steps = store.read(ref)["steps"]
    assert steps[2]["t_start"] is not None and steps[4]["t_start"] == pytest.approx(20.0, abs=0.1)
    assert steps[5]["t_start"] == steps[4]["t_end"]  # after the window: the frozen end


def test_a_zero_stop_after_stops_the_moment_the_to_step_opens(tmp_path):
    engine, recorder, *_ = make_engine(
        tmp_path, [prompt("a"), prompt("b"), prompt("c")], recording={"from": "a", "to": "b", "stop_after_s": 0}
    )
    engine.start(None, "t")
    press(engine)
    assert recorder.stopped == 1 and current(engine)["step_id"] == "b"


def test_a_run_with_the_default_window_stops_the_recording_when_it_completes(tmp_path):
    engine, recorder, clock, hub, _ = make_engine(tmp_path, [prompt("a")], recording={"stop_after_s": 3})
    engine.start(None, "t")
    press(engine)
    assert hub.parts["run"]["state"] == "finishing" and recorder.stopped == 0
    clock.advance(3)
    engine.tick()
    assert recorder.stopped == 1 and hub.parts["run"]["ended"] == {"kind": "completed"}


def test_a_recorder_that_ends_on_its_own_aborts_the_run(tmp_path):
    engine, recorder, _, hub, store = make_engine(tmp_path, [prompt("a"), prompt("b")])
    ref = engine.start(None, "t")
    recorder.recording = False
    engine.recording_ended(ref, "Dongle unplugged")
    engine.tick()
    assert hub.parts["run"]["ended"] == {"kind": "aborted", "reason": "Dongle unplugged"}
    assert store.read(ref)["verdict"]["aborted"] == "Dongle unplugged"


def test_a_keyup_takes_the_tags_in_force_when_it_started(tmp_path):
    steps = [
        {"id": "ra", "block": "set-tags", "text": "A", "tags": {"radio": "A"}},
        prompt("one"),
        {"id": "rb", "block": "set-tags", "text": "B", "tags": {"radio": "B"}},
        prompt("two"),
    ]
    engine, recorder, _, _, store = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    recorder.t = 1.0
    press(engine)  # tags A from t=1
    recorder.t = 5.0
    press(engine)  # one done
    recorder.t = 10.0
    press(engine)  # tags B from t=10
    assert engine.keyup_context(ref, 0.5) == {"tags": {}, "step": "ra#1"}
    # A key-up that began at 9 s (and would only be reported later) still has radio A...
    assert engine.keyup_context(ref, 9.0) == {"tags": {"radio": "A"}, "step": "rb#1"}
    # ...and one that began at 10.5 s has B.
    assert engine.keyup_context(ref, 10.5) == {"tags": {"radio": "B"}, "step": "two#1"}
    record = store.read(ref)
    assert bind_keyup(record, 9.0, 9.5)["tags"] == {"radio": "A"}
    assert bind_keyup(record, 10.5, 11)["tags"] == {"radio": "B"}


def test_marker_tags_apply_from_the_markers_time(tmp_path):
    engine, recorder, _, hub, store = make_engine(tmp_path, [prompt("a")])
    ref = engine.start(None, "t")
    recorder.t = 30.0
    engine.mark_added(ref, {"t": 12.0, "key": "1", "label": "Voice"}, {"kind": "voice"})
    engine.mark_added(ref, {"t": 14.0, "key": "3", "label": "Plain"}, None)  # no tags: nothing to do
    engine.tick()
    assert hub.parts["run"]["tags"] == {"kind": "voice"}
    assert engine.keyup_context(ref, 11.9)["tags"] == {}
    assert engine.keyup_context(ref, 12.1)["tags"] == {"kind": "voice"}
    assert store.read(ref)["tags_timeline"][-1]["source"] == "marker:1"


def test_input_binds_the_midpoint_of_the_latest_keyup_or_a_picked_one(tmp_path):
    fields = [
        {"name": "rx", "type": "choice", "options": ["Good", "Bad"]},
        {"name": "note", "type": "text", "required": False},
    ]
    steps = [
        {"id": "i1", "block": "input", "text": "Q", "bind": "latest-keyup", "fields": fields},
        {"id": "i2", "block": "input", "text": "Q", "bind": "pick", "fields": fields},
    ]
    engine, recorder, _, _, store = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    with pytest.raises(RunError) as none_yet:
        press(engine, "input", {"values": {"rx": "Good"}})
    assert none_yet.value.status == 400
    recorder.keyups = [{"t0": 1.0, "t1": 2.0}, {"t0": 4.0, "t1": 6.0}]
    with pytest.raises(RunError) as bad:
        press(engine, "input", {"values": {"rx": "Maybe"}})
    assert bad.value.fields["rx"].startswith("Choose one of")
    press(engine, "input", {"values": {"rx": "Good", "note": " ok "}, "device": "phone"})
    with pytest.raises(RunError) as unpicked:
        press(engine, "input", {"values": {"rx": "Bad"}})
    assert unpicked.value.status == 400 and "keyup_t" in unpicked.value.fields
    press(engine, "input", {"values": {"rx": "Bad"}, "keyup_t": 1.5})
    inputs = store.read(ref)["inputs"]
    assert [(i["step_uid"], i["bind"], i["t"], i["values"]) for i in inputs] == [
        ("i1#1", "keyup", 5.0, {"rx": "Good", "note": "ok"}),
        ("i2#1", "keyup", 1.5, {"rx": "Bad"}),
    ]
    assert inputs[0]["device"] == "phone"
    # It names a time, so the final key-up that covers that time takes it, whatever its number.
    record = store.read(ref)
    assert bind_keyup(record, 4.1, 5.9)["input"] == {"rx": "Good", "note": "ok"}
    assert bind_keyup(record, 0.9, 2.1)["input"] == {"rx": "Bad"}
    assert bind_keyup(record, 7.0, 8.0)["input"] == {}


def test_input_field_types_and_required_are_checked(tmp_path):
    fields = [
        {"name": "n", "type": "int"},
        {"name": "x", "type": "number", "required": False},
        {"name": "who", "type": "text"},
    ]
    engine, *_ = make_engine(tmp_path, [{"id": "i", "block": "input", "text": "Q", "bind": "run", "fields": fields}])
    engine.start(None, "t")
    with pytest.raises(RunError) as bad:
        press(engine, "input", {"values": {"n": 1.5, "x": "abc", "extra": 1}})
    assert set(bad.value.fields) == {"n", "x", "who", "extra"} and bad.value.status == 400
    press(engine, "input", {"values": {"n": "3", "x": "2.5", "who": "me"}})
    assert engine.view()["ended"] == {"kind": "completed"}


def test_placeholders_are_filled_for_display_only():
    values = {"radio": "A", "run_id": "r1", "firmware": "9.9"}
    assert fill("{radio} on {firmware} ({run_id}) {nope} {{x}}", values) == "A on 9.9 (r1) {nope} {x}"
    assert fill(None, values) is None


def test_the_text_of_a_step_shows_the_tags_in_force(tmp_path):
    steps = [
        {"id": "ra", "block": "set-tags", "text": "A", "tags": {"radio": "A"}},
        prompt("go", text="Radio {radio}, build {firmware}", hint="Run {run_id}"),
    ]
    engine, *_ = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    press(engine)
    assert current(engine)["text"] == "Radio A, build 9.9" and current(engine)["hint"] == f"Run {ref.id}"


def test_shutdown_marks_the_active_step_and_a_restart_marks_a_crashed_run_interrupted(tmp_path):
    engine, _, _, hub, store = make_engine(tmp_path, [prompt("a"), prompt("b")])
    ref = engine.start(None, "t")
    engine.shutdown()
    record = store.read(ref)
    assert record["steps"][0]["status"] == "aborted" and hub.parts["run"]["ended"]["kind"] == "interrupted"

    # A crash leaves the recorder's state as "recording" and a step active; recover() settles both.
    engine2, _, _, _, store2 = make_engine(tmp_path / "two", [prompt("a")])
    ref2 = engine2.start(None, "t")
    assert store2.read(ref2)["steps"][0]["status"] == "active"
    store2.modify(ref2, lambda record: record.update(state="recording"))
    store2.recover()
    after = store2.read(ref2)
    assert after["state"] == "interrupted" and after["steps"][0]["status"] == "aborted"
    assert "stopped while this run was active" in after["steps"][0]["reason"]
    json.dumps(after)


def test_a_free_run_start_clears_the_ended_card(tmp_path):
    engine, _, _, hub, _ = make_engine(tmp_path, [prompt("a")])
    engine.start(None, "t")
    press(engine)
    assert hub.parts["run"]["state"] == "ended"
    engine.discard_ended()
    assert hub.parts["run"] is None


def test_a_second_run_cannot_start_while_one_is_going(tmp_path):
    engine, *_ = make_engine(tmp_path, [prompt("a")])
    engine.start(None, "t")
    with pytest.raises(RunError) as busy:
        engine.start(None, "t")
    assert busy.value.status == 409


def test_a_snapshot_that_cannot_be_read_stops_the_armed_recorder(tmp_path, monkeypatch):
    engine, recorder, _, hub, store = make_engine(tmp_path, [prompt("a")])
    real = store.read
    calls = []

    def flaky(ref):
        if not calls:
            calls.append(ref)
            raise OSError("disk went away")
        return real(ref)

    monkeypatch.setattr(store, "read", flaky)
    with pytest.raises(RunError) as failed:
        engine.start(None, "t")
    assert failed.value.status == 409 and recorder.stopped == 1 and not recorder.recording
    assert hub.parts.get("run") is None  # no half-started run is shown


def test_a_marker_that_arrives_late_is_inserted_in_time_order():
    from workbench.run.tags import TagState, tags_at

    state = TagState()
    state.apply({"radio": "A"}, None, 1, "ra#1")
    state.apply({"radio": "B"}, 10.0, 3, "rb#1")
    state.apply({"kind": "voice"}, 8.0, 4, "marker:1")  # pressed at 8 s, reported after the step at 10 s
    assert [e["source"] for e in state.timeline] == ["ra#1", "marker:1", "rb#1"]
    assert tags_at(state.timeline, 9.0) == {"radio": "A", "kind": "voice"}
    assert tags_at(state.timeline, 10.5) == {"radio": "B", "kind": "voice"}  # the later step's own change still wins
    assert state.current == {"radio": "B", "kind": "voice"}
    assert tags_at(state.timeline, 7.0) == {"radio": "A"}


def test_an_input_asks_the_analysis_lane_to_retest_once_there_is_a_revision(tmp_path):
    from types import SimpleNamespace

    asked = []
    lane = SimpleNamespace(retest=asked.append, request=lambda *a, **k: None, is_busy=lambda ref: False)
    fields = [{"name": "rx", "type": "choice", "options": ["Good", "Bad"]}]
    steps = [{"id": f"i{n}", "block": "input", "text": "Q", "bind": "run", "fields": fields} for n in (1, 2)]
    engine, _, _, _, store = make_engine(tmp_path, steps, analysis=lane)
    ref = engine.start(None, "t")
    press(engine, "input", {"values": {"rx": "Good"}})
    assert asked == []  # nothing has been analysed yet, so there is nothing to retest
    store.update(ref, analysis={"current_rev": 1})
    press(engine, "input", {"values": {"rx": "Bad"}})
    assert asked == [ref]


def test_a_latest_keyup_input_takes_a_key_up_picked_on_the_page_instead(tmp_path):
    fields = [{"name": "rx", "type": "choice", "options": ["Good", "Bad"]}]
    steps = [
        {"id": "i1", "block": "input", "text": "Q", "bind": "latest-keyup", "fields": fields},
        {"id": "i2", "block": "input", "text": "Q", "bind": "latest-keyup", "fields": fields},
    ]
    engine, recorder, _, _, store = make_engine(tmp_path, steps)
    ref = engine.start(None, "t")
    recorder.keyups = [{"t0": 1.0, "t1": 2.0}, {"t0": 4.0, "t1": 6.0}]
    for bad in ("nonsense", -1, True, float("nan")):  # present but unusable: refused, as `pick` does
        with pytest.raises(RunError) as refused:
            press(engine, "input", {"values": {"rx": "Good"}, "keyup_t": bad})
        assert refused.value.status == 400 and "keyup_t" in refused.value.fields
    press(engine, "input", {"values": {"rx": "Good"}, "keyup_t": 1.5})  # the earlier key-up, picked
    press(engine, "input", {"values": {"rx": "Bad"}})  # absent: the latest one
    assert [i["t"] for i in store.read(ref)["inputs"]] == [1.5, 5.0]


def test_a_press_for_a_step_that_moved_on_is_stale_and_other_refusals_are_not(tmp_path):
    steps = [{"id": "t1", "block": "timer", "seconds": 30, "text": "Wait"}]
    engine, _, _, _, _ = make_engine(tmp_path, steps)
    engine.start(None, "t")
    with pytest.raises(RunError) as late:
        engine.command("gone#1", "next", {})
    assert late.value.stale
    with pytest.raises(RunError) as early:
        engine.command("t1#1", "next", {})  # the timer has not been started
    assert early.value.status == 409 and not early.value.stale
    assert isinstance(engine.view()["now"], float)


# -- screen-log drafts: Skip, Redo and Abort never lose a photo --

SHOT_JPEG = b"\xff\xd8photo\xff\xd9"
SHOT_STEPS = [
    {
        "id": "log",
        "block": "input",
        "text": "Copy",
        "bind": "run",
        "fields": [{"name": "rows", "type": "screen-log", "screen": "d890-list@1"}],
    },
    prompt("after"),
]


def add_shot(engine, ref, uid="log#1", client_id="client-0001"):
    folder = engine.store.path(ref, f"inputs/{uid}/rows")
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / f".up-{client_id}.part"
    temp.write_bytes(SHOT_JPEG)
    meta = {
        "client_id": client_id,
        "frame": (1080, 1920),
        "screen_box": (0, 0, 8, 8),
        "zoom": "1.0",
        "device": "",
        "bytes": 9,
    }
    return engine.add_shot(uid, "rows", temp, meta)


def test_skip_and_redo_with_screens_ask_first_and_with_discard_keep_the_photos(tmp_path):
    engine, _, _, hub, store = make_engine(tmp_path, SHOT_STEPS)
    ref = engine.start(None, "t")
    add_shot(engine, ref)
    add_shot(engine, ref, client_id="client-0002")
    for verb, word in (("skip", "Skip"), ("redo", "Redo")):
        with pytest.raises(RunError) as ask:
            engine.command("log#1", verb, {})
        assert ask.value.status == 409 and ask.value.fields == {"discard": "confirm"}
        assert (
            str(ask.value)
            == f"The phone has 2 screens for this step. {word} anyway? The photos stay in the run folder."
        )
    assert len(hub.parts["screens"]["fields"]["rows"]["shots"]) == 2  # asking changed nothing
    engine.command("log#1", "redo", {"discard": True})
    record = store.read(ref)
    assert record["screen_drafts"] == [
        {"step_uid": "log#1", "field": "rows", "state": "abandoned", "shots": ["s01", "s02"], "reason": "redone"}
    ]
    folder = store.path(ref, "inputs/log#1/rows")
    assert sorted(item.name for item in folder.glob("*.jpg")) == ["s01.jpg", "s02.jpg"]  # kept
    assert '"state": "abandoned"' in (folder / "draft.json").read_text(encoding="utf-8")
    # the new attempt has its own, empty draft in its own folder
    assert hub.parts["screens"]["uid"] == "log#2"
    assert hub.parts["screens"]["fields"]["rows"]["shots"] == []
    add_shot(engine, ref, uid="log#2", client_id="client-0003")
    assert [item.name for item in store.path(ref, "inputs/log#2/rows").glob("*.jpg")] == ["s01.jpg"]
    with pytest.raises(RunError):
        engine.command("log#2", "skip", {"discard": "yes"})  # only a real true counts
    engine.command("log#2", "skip", {"discard": True})
    assert [item["reason"] for item in store.read(ref)["screen_drafts"]] == ["redone", "skipped"]
    assert engine.view()["current"]["uid"] == "after#1"


def test_skip_with_no_screens_needs_no_confirmation(tmp_path):
    engine, *_ = make_engine(tmp_path, SHOT_STEPS)
    engine.start(None, "t")
    engine.command("log#1", "skip", {})
    assert engine.view()["current"]["uid"] == "after#1"


def test_abort_closes_the_draft_with_its_reason_and_keeps_the_photos(tmp_path):
    engine, _, _, hub, store = make_engine(tmp_path, SHOT_STEPS)
    ref = engine.start(None, "t")
    add_shot(engine, ref)
    engine.abort("The radio fell over")
    record = store.read(ref)
    assert record["screen_drafts"] == [
        {"step_uid": "log#1", "field": "rows", "state": "abandoned", "shots": ["s01"], "reason": "The radio fell over"}
    ]
    assert store.path(ref, "inputs/log#1/rows/s01.jpg").read_bytes() == SHOT_JPEG
    assert hub.parts["screens"] is None
    with pytest.raises(RunError) as late:  # a photo that arrives after the end is kept as an orphan
        add_shot(engine, ref, client_id="client-0009")
    assert late.value.extra == {"kept": True}


def test_the_screens_part_is_null_except_on_a_step_with_a_screen_log(tmp_path):
    engine, _, _, hub, _ = make_engine(tmp_path, [prompt("first"), *SHOT_STEPS])
    engine.start(None, "t")
    assert hub.parts["screens"] is None and engine.view()["current"]["screens"] is False
    press(engine)
    part = hub.parts["screens"]
    assert set(part) == {"run", "uid", "fields"} and part["uid"] == "log#1"
    keys = {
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
    assert set(part["fields"]["rows"]) == keys
    assert engine.view()["current"]["screens"] is True
    assert part["fields"]["rows"]["reader"]["engine"] == "off"
    press(engine, "skip")
    assert hub.parts["screens"] is None


def test_a_submit_closes_the_draft_and_the_entry_keeps_the_screens_summary(tmp_path):
    engine, _, _, _hub, store = make_engine(tmp_path, SHOT_STEPS)
    ref = engine.start(None, "t")
    add_shot(engine, ref)
    rev = engine.screen_rev("log#1", "rows")
    with pytest.raises(RunError) as old:
        engine.command("log#1", "input", {"values": {"rows": "1 a"}, "shots": {"rows": {"rev": rev - 1}}})
    assert str(old.value) == "A new screen arrived; check it, then submit"
    engine.command("log#1", "input", {"values": {"rows": "1 a"}, "shots": {"rows": {"rev": rev}}})
    record = store.read(ref)
    summary = {"shots": ["s01"], "screen": "d890-list@1", "readers": [], "edited_rows": 0, "plain": False}
    assert record["inputs"][0]["screens"] == {"rows": summary}
    assert record["screen_drafts"][0]["state"] == "submitted"
