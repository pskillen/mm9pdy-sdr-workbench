"""Tests and verdicts: applying, threshold votes, python tests with run helpers, roll-up, run verdict, tests-only pass."""

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from plugin_helpers import IQ, with_project
from project_helpers import UV5R, copy_project, edit_manifest

from workbench.analysis import tests_eval, verdicts, worker
from workbench.analysis.verdicts import Vote, roll_up
from workbench.profiles import resolve_profile
from workbench.sdk import synthetic
from workbench.sdk.run import Run, keyup_from_record

ROW = {"n": 1, "t0": 1.0, "t1": 2.0, "tags": {"kind": "voice", "radio": "A"}, "step": "send#2", "marker": "Voice"}
VOICE = {
    "id": "v",
    "kind": "threshold",
    "applies": {"tags": {"kind": "voice"}},
    "pass": "levels.rms >= 20",
    "warn": "levels.rms >= 10",
}


# -- applies -------------------------------------------------------------------------------------------------------


def test_a_test_with_no_rule_applies_everywhere():
    assert tests_eval.applies({"id": "x"}, ROW)


def test_tags_must_all_match_and_a_missing_tag_does_not_apply():
    assert tests_eval.applies({"applies": {"tags": {"kind": "voice"}}}, ROW)
    assert not tests_eval.applies({"applies": {"tags": {"kind": "data"}}}, ROW)
    assert not tests_eval.applies({"applies": {"tags": {"kind": "voice", "rate": 1200}}}, ROW)
    assert tests_eval.applies(
        {"applies": {"tags": {"rate": 1200}}}, {**ROW, "tags": {"rate": "1200"}}
    )  # 1200 or "1200"
    assert not tests_eval.applies({"applies": {"tags": {"kind": "voice"}}}, {**ROW, "tags": {}})


def test_steps_match_the_step_id_or_the_uid_with_globs():
    assert tests_eval.applies({"applies": {"steps": ["send"]}}, ROW)  # `send#2` is attempt 2 of step `send`
    assert tests_eval.applies({"applies": {"steps": ["se*"]}}, ROW)
    assert tests_eval.applies({"applies": {"steps": ["send#2"]}}, ROW)
    assert not tests_eval.applies({"applies": {"steps": ["pc*"]}}, ROW)
    assert not tests_eval.applies({"applies": {"steps": ["send"]}}, {**ROW, "step": None})  # a free run has no steps


def test_markers_and_scope():
    assert tests_eval.applies({"applies": {"markers": ["Voice", "Other"]}}, ROW)
    assert not tests_eval.applies({"applies": {"markers": ["Other"]}}, ROW)
    assert not tests_eval.applies({"applies": {"markers": ["Voice"]}}, {**ROW, "marker": None})
    assert not tests_eval.applies({"applies": {"scope": "run"}}, ROW)
    assert tests_eval.applies(
        {"applies": {"scope": "run", "tags": {"kind": "x"}}}, ROW, "run"
    )  # run scope: no row rules


# -- threshold votes -----------------------------------------------------------------------------------------------


def vote(test, values, row=ROW, failed=None):
    return tests_eval.run_threshold(test, row, values, failed)


def test_pass_then_warn_then_fail_with_the_values_in_the_reason():
    assert vote(VOICE, {"levels": {"rms": 31.0}}).verdict == "pass"
    warned = vote(VOICE, {"levels": {"rms": 14.0}})
    assert warned.verdict == "warn" and "levels.rms = 14" in warned.reason
    failed = vote(VOICE, {"levels": {"rms": 2.234}})
    assert failed.verdict == "fail" and failed.status == "ok"
    assert failed.reason == "needs levels.rms >= 10; got levels.rms = 2.234"


def test_a_test_with_no_warn_goes_straight_from_pass_to_fail():
    test = {"id": "t", "pass": "levels.rms >= 20"}
    assert vote(test, {"levels": {"rms": 1}}).verdict == "fail"


def test_the_why_travels_with_the_vote():
    found = vote({**VOICE, "why": "Dead carrier"}, {"levels": {"rms": 1}}).as_dict()
    assert found["why"] == "Dead carrier" and found["source"] == "v" and found["kind"] == "test"


def test_a_missing_value_is_unrated_with_the_reason_never_a_fail():
    test = {"id": "t", "pass": "fsk2.crc_ok == true"}
    assert vote(test, {}, failed={"fsk2": "error"}).reason == "needs fsk2.crc_ok; fsk2 errored"
    assert vote(test, {}, failed={"fsk2": "timeout"}).reason == "needs fsk2.crc_ok; fsk2 timed out"
    assert vote(test, {}).reason == "needs fsk2.crc_ok; fsk2 has no result for this key-up"
    assert vote(test, {"fsk2": {}}).reason == "needs fsk2.crc_ok; fsk2 has no value 'crc_ok' here"
    for found in (vote(test, {}, failed={"fsk2": "error"}), vote(test, {})):
        assert found.verdict == "unrated" and found.status == "ok"


def test_input_and_tag_refs_before_timelines_exist_are_unrated():
    typed = {"id": "t", "pass": 'input.rx == "Good"'}
    assert vote(typed, {}).verdict == "unrated" and "nothing was typed" in vote(typed, {}).reason
    assert vote(typed, {}, {**ROW, "input": {"rx": "Good"}}).verdict == "pass"
    assert vote(typed, {}, {**ROW, "input": {"rx": "Bad"}}).verdict == "fail"
    free = vote({"id": "t", "pass": "tags.rate == 1200"}, {}, {**ROW, "tags": {}})
    assert free.verdict == "unrated" and "no tag" in free.reason
    assert vote({"id": "t", "pass": "tags.rate == 1200"}, {}, {**ROW, "tags": {"rate": 1200}}).verdict == "pass"


def test_a_pass_that_cannot_be_judged_makes_the_test_unrated_even_if_warn_is_met():
    test = {"id": "t", "pass": "levels.a >= 1 and levels.b >= 1", "warn": "levels.a >= 1"}
    assert vote(test, {"levels": {"a": 5}}).verdict == "unrated"  # b is missing: pass cannot be judged
    assert vote(test, {"levels": {"a": 5, "b": 0}}).verdict == "warn"
    assert vote(test, {"levels": {"a": 0}}).verdict == "fail"  # a definite False in pass, and warn False


def test_a_bad_expression_is_an_error_not_a_verdict():
    found = vote({"id": "t", "pass": "levels.rms >>> 3"}, {})
    assert found.status == "error" and found.verdict is None and "not valid" in found.reason


# -- roll-up --------------------------------------------------------------------------------------------------------


def test_roll_up_takes_the_worst_rated_vote_with_its_source():
    votes = [
        Vote("a", "test", verdict="pass", reason="ok"),
        Vote("b", "test", verdict="fail", reason="seq 14, expected 13", refs=[6]),
        Vote("c", "analyser", verdict="warn", reason="meh"),
        Vote("d", "test", verdict="fail", reason="second"),
    ]
    found = roll_up(votes)
    assert found == {
        "verdict": "fail",
        "source": "b",
        "reason": "seq 14, expected 13",
        "sources": ["b", "d"],
        "refs": [6],
    }


def test_unrated_never_counts_as_a_pass_and_never_hides_a_warn_or_fail():
    assert roll_up([Vote("a", "test", verdict="unrated", reason="r")])["verdict"] == "unrated"
    mixed = roll_up([Vote("a", "test", verdict="unrated", reason="could not judge"), Vote("b", "test", verdict="pass")])
    assert mixed["verdict"] == "unrated" and mixed["source"] == "a" and mixed["reason"] == "could not judge"
    assert roll_up([Vote("a", "test", verdict="unrated"), Vote("b", "test", verdict="warn")])["verdict"] == "warn"
    assert roll_up([Vote("a", "test", verdict="unrated"), Vote("b", "test", verdict="fail")])["verdict"] == "fail"
    assert verdicts.worse("unrated", "pass") and verdicts.worse("warn", "unrated") and verdicts.worse("pass", None)


def test_an_analysers_unrated_does_not_outrank_a_pass_but_a_tests_does():
    analyser = Vote("fsk", "analyser", verdict="unrated", reason="no frame sync")
    assert roll_up([analyser, Vote("t", "test", verdict="pass")])["verdict"] == "pass"
    assert roll_up([analyser, Vote("t", "test", verdict="warn")])["verdict"] == "warn"
    alone = roll_up([analyser])
    assert alone["verdict"] == "unrated" and alone["reason"] == "no frame sync"  # nothing else judged
    both = roll_up(
        [analyser, Vote("t", "test", verdict="unrated", reason="no input"), Vote("p", "test", verdict="pass")]
    )
    assert both["verdict"] == "unrated" and both["source"] == "t"


def test_nothing_voted_is_unrated_and_errors_are_not_verdicts():
    assert roll_up([]) == {"verdict": "unrated", "source": None, "reason": "no tests apply", "sources": [], "refs": []}
    only_error = roll_up([Vote("a", "test", status="error", reason="boom")])
    assert only_error["verdict"] == "unrated" and "error" in only_error["reason"]
    mixed = roll_up([Vote("a", "test", status="error", reason="boom"), Vote("b", "test", verdict="pass")])
    assert mixed["verdict"] == "pass"  # an errored test does not turn a pass into anything


def test_run_verdict_view_aborts_and_overrides():
    computed = {"status": "pass", "source": "x", "reason": "r", "keyup": 1}
    plain = verdicts.run_verdict_view(computed, None)
    assert plain["status"] == "pass" and plain["set_by_you"] is False and plain["computed"] == computed
    aborted = verdicts.run_verdict_view(computed, {"aborted": "Stopped by you"})
    assert aborted["computed"]["status"] == "aborted" and aborted["computed"]["reason"] == "Stopped by you"
    assert aborted["status"] == "aborted"
    over = verdicts.run_verdict_view(computed, {"aborted": "x", "override": {"status": "fail", "note": "n"}})
    assert over["status"] == "fail" and over["set_by_you"] is True and over["computed"]["status"] == "aborted"
    bad = verdicts.run_verdict_view(computed, {"override": {"status": "banana"}})
    assert bad["status"] == "pass" and bad["set_by_you"] is False


# -- the Run helpers ------------------------------------------------------------------------------------------------


def rec(n, t0, t1, tags=None, values=None, **extra):
    return {"n": n, "t0": t0, "t1": t1, "tags": tags or {}, "values": values or {}, **extra}


def test_run_previous_between_keyups_input_and_tags_at():
    spec = {
        "keyups": [
            rec(1, 1, 2, {"radio": "A", "kind": "data"}, {"fsk2": {"crc_ok": True, "fields": {"seq": 1}}}),
            rec(2, 3, 4, {"radio": "A", "kind": "data"}, {"fsk2": {"crc_ok": False, "fields": {}}}),
            rec(3, 5, 6, {"radio": "B", "kind": "data"}, {"fsk2": {"crc_ok": True, "fields": {"seq": 9}}}),
            rec(4, 7, 8, {"radio": "A", "kind": "data"}, {"fsk2": {"crc_ok": True, "fields": {"seq": 2}}}),
            rec(5, 9, 10, {"radio": "A", "kind": "voice"}, {}),
        ],
        "marks": [{"t": 2.5, "label": "Power cycled"}, {"t": 8.5, "label": "Later"}],
        "steps": [
            {"step_id": "pc1", "t_start": 6.5},
            {"step_id": "send", "t_start": 3.0},
            {"step_id": "x", "t_start": None},
        ],
        "inputs": [
            {"bind": "run", "values": {"fw": "0.9"}},
            {"bind": "run", "values": {"cell": 3}},
            {"bind": "keyup", "t": 1.5, "values": {"rx": "Good"}},
        ],
        "tags_timeline": [{"t": None, "tags": {"radio": "A"}}, {"t": 5.0, "tags": {"radio": "B"}}],
    }
    run = Run.from_record(spec)
    k = {item.n: item for item in run.keyups()}
    assert [item.n for item in run.keyups()] == [1, 2, 3, 4, 5]
    assert [item.n for item in run.keyups(tags={"radio": "A", "kind": "data"})] == [1, 2, 4]
    assert run.previous(k[4], tags={"radio": "A", "kind": "data"}).n == 2  # the latest earlier one, decoded or not
    assert run.previous(k[4], tags={"radio": "A", "kind": "data"}, decoded="fsk2").n == 1  # crc failed on 2
    assert run.previous(k[1], tags={"radio": "A"}) is None
    assert run.previous(k[4], tags={"radio": "B"}, decoded="fsk2").n == 3
    assert run.previous(k[5], decoded="nothing") is None  # an analyser nothing has
    assert run.between(k[1], k[2], marker="Power cycled") is True
    assert run.between(k[2], k[1], marker="Power cycled") is True  # either order
    assert run.between(k[3], k[4], marker="Power cycled") is False
    assert run.between(k[1], k[4], marker="Pow*") is True
    assert run.between(k[3], k[4], step="pc*") is True and run.between(k[1], k[2], step="pc*") is False
    assert run.between(k[1], k[2]) is False
    assert run.input == {"fw": "0.9", "cell": 3}
    assert (
        run.tags_at(4.0) == {"radio": "A"}
        and run.tags_at(5.0) == {"radio": "B"}
        and run.tags_at(None) == {"radio": "B"}
    )
    assert keyup_from_record(spec["keyups"][0]).values["fsk2"]["fields"]["seq"] == 1


# -- whole runs -----------------------------------------------------------------------------------------------------


def make_data_run(tmp_path, seqs=(3, 4, 2), *, marks=None, extra=None):
    """A run of FSK frames from radio A (one per seq) under a copy of the UV-5R project."""
    project = copy_project(UV5R, tmp_path / "proj")
    profile = resolve_profile("bk4819-2fsk@2", project, None)
    frames = [synthetic.fsk_frame(profile, 16, seq, 1200, pad=0.5, seed=seq) for seq in seqs]
    folder = tmp_path / "run"
    folder.mkdir()
    np.concatenate(frames).astype(np.uint8).tofile(folder / "iq.u8")
    record = {
        "dongle": {"sample_rate": 240_000, "offset_hz": 50_000},
        "marks": marks or [],
        "tags_timeline": [{"t": None, "wall": 1, "tags": {"kind": "data", "radio": "A"}, "source": "x#1"}],
        **(extra or {}),
    }
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    with_project(folder, project)
    return folder, project


def read_tests(folder, rev=1):
    return json.loads((folder / "analysis" / f"rev-{rev}" / "tests.json").read_text(encoding="utf-8"))


def votes_of(body, n):
    return {v["source"]: v for v in body["keyups"][str(n)]["votes"]}


def edit_run(folder, **keys):
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record.update(keys)
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    return record


def test_seq_increments_passes_then_warns_when_the_seq_goes_back_with_no_marker(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    analyse(folder)
    body = read_tests(folder)
    assert votes_of(body, 1)["seq-increments"]["verdict"] == "unrated"
    assert votes_of(body, 1)["seq-increments"]["reason"] == "first decoded send from this radio"
    second = votes_of(body, 2)["seq-increments"]
    assert (second["verdict"], second["reason"], second["refs"]) == ("pass", "seq 4 = 3 + 1", [1])
    third = votes_of(body, 3)["seq-increments"]
    assert third["verdict"] == "warn" and third["refs"] == [2] and "power cycle not marked" in third["reason"]
    assert body["keyups"]["3"]["verdict"]["verdict"] == "warn"
    assert body["keyups"]["3"]["verdict"]["source"] == "seq-increments"
    assert body["run"]["computed"] == {
        "status": "warn",
        "source": "seq-increments",
        "reason": third["reason"],
        "keyup": 3,
        "sources": ["seq-increments"],
        "refs": [2],
    }
    # Key-up 1 has nothing to compare with and key-up 2 has nothing typed for rx-matches-air: pass + unrated is
    # unrated for both, and the run's warn is still the worst.
    assert body["run"]["counts"] == {"pass": 0, "warn": 1, "fail": 0, "unrated": 2}
    assert body["keyups"]["1"]["verdict"]["verdict"] == "unrated"


def test_a_power_cycled_marker_between_the_sends_makes_the_restart_a_pass(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    summary = analyse(folder)[0]
    t1 = summary["keyups"][1]["t1"]
    edit_run(folder, marks=[{"t": t1 + 0.1, "label": "Power cycled", "key": "3", "nonce": "a"}])
    worker.retest_run(folder, 2)
    third = votes_of(read_tests(folder, 2), 3)["seq-increments"]
    assert third["verdict"] == "pass" and third["reason"] == "seq restarted at 2 after a power cycle"


def test_a_step_with_a_matching_id_between_the_sends_also_counts(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    summary = analyse(folder)[0]
    t1 = summary["keyups"][1]["t1"]
    edit_run(folder, steps=[{"uid": "pc1#1", "step_id": "pc1", "attempt": 1, "status": "done", "t_start": t1 + 0.2}])
    worker.retest_run(folder, 2)
    assert votes_of(read_tests(folder, 2), 3)["seq-increments"]["verdict"] == "pass"


def test_a_jump_forward_fails_with_the_expected_seq(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path, seqs=(3, 9))
    analyse(folder)
    second = votes_of(read_tests(folder), 2)["seq-increments"]
    assert second["verdict"] == "fail" and second["reason"] == "seq 9, expected 4"


def test_an_errored_analyser_makes_its_tests_unrated_and_counts_as_an_error_not_a_fail(tmp_path, analyse, monkeypatch):
    folder, _ = make_data_run(tmp_path)

    def broken(loaded, profiles):
        raise RuntimeError("decoder blew up")

    monkeypatch.setattr(worker.fsk2, "run", broken)
    summary = analyse(folder)[0]
    body = read_tests(folder)
    for n in ("1", "2", "3"):
        votes = {v["source"]: v for v in body["keyups"][n]["votes"]}
        assert votes["send-decodes"]["verdict"] == "unrated"
        assert votes["send-decodes"]["reason"] == "needs fsk2.crc_ok; fsk2 errored"
        assert votes["seq-increments"]["verdict"] == "unrated"
        assert votes["seq-increments"]["reason"] == "needs fsk2; fsk2 errored"
        assert votes["fsk2"]["status"] == "error" and votes["fsk2"]["verdict"] is None
        # on-frequency still passes, but the tests that could not judge keep it from counting as a pass
        assert body["keyups"][n]["verdict"]["verdict"] == "unrated"
    assert body["run"]["counts"]["fail"] == 0
    assert body["run"]["computed"]["status"] == "unrated"
    assert body["run"]["errors"]["analysers"] == 3 and body["run"]["errors"]["tests"] == 0
    assert {e["source"] for e in body["run"]["errors"]["items"]} == {"fsk2"}
    assert summary["errors"] == 3


def test_a_python_test_that_crashes_is_an_error_and_the_others_carry_on(tmp_path, analyse):
    folder, project = make_data_run(tmp_path)
    (project / "tests" / "seq_increments.py").write_text(
        'VERSION = "1"\nNEEDS = ["fsk2"]\ndef check(keyup, run):\n    return 1 / 0\n', encoding="utf-8"
    )
    with_project(folder, project)
    analyse(folder)
    body = read_tests(folder)
    crashed = votes_of(body, 2)["seq-increments"]
    assert crashed["status"] == "error" and crashed["verdict"] is None and "ZeroDivisionError" in crashed["reason"]
    assert votes_of(body, 2)["send-decodes"]["verdict"] == "pass"
    # send-decodes passes but rx-matches-air could not judge (nothing typed): pass + unrated is unrated
    assert body["keyups"]["2"]["verdict"]["verdict"] == "unrated"
    assert body["keyups"]["2"]["verdict"]["source"] == "rx-matches-air"
    assert body["run"]["computed"]["status"] == "unrated"  # an error is counted, never a verdict about the radio
    assert body["run"]["errors"]["tests"] == 3


def test_a_python_test_returning_junk_is_refused_as_an_error(tmp_path, analyse):
    folder, project = make_data_run(tmp_path, seqs=(3,))
    (project / "tests" / "seq_increments.py").write_text(
        'VERSION = "1"\nNEEDS = []\ndef check(keyup, run):\n    return {"status": "great"}\n', encoding="utf-8"
    )
    with_project(folder, project)
    analyse(folder)
    found = votes_of(read_tests(folder), 1)["seq-increments"]
    assert found["status"] == "error" and "verdict status must be one of" in found["reason"]


def test_a_run_scope_python_test_votes_on_the_run(tmp_path, analyse):
    folder, project = make_data_run(tmp_path)
    (project / "tests" / "rx_matches_air.py").write_text(
        'from workbench.sdk import verdict\nVERSION = "1"\nSCOPE = "run"\nNEEDS = []\n'
        "def check(keyup, run):\n"
        "    assert keyup is None\n"
        '    n = len(run.keyups(tags={"kind": "data"}))\n'
        '    return verdict("fail", f"only {n} sends, wanted 5", refs=[run.keyups()[0].n])\n',
        encoding="utf-8",
    )
    edit_manifest(project, lambda m: m["tests"][4].pop("applies"))
    with_project(folder, project)
    analyse(folder)
    body = read_tests(folder)
    assert [v["source"] for v in body["run"]["votes"]] == ["rx-matches-air"]
    assert body["run"]["votes"][0]["reason"] == "only 3 sends, wanted 5" and body["run"]["votes"][0]["refs"] == [1]
    assert body["run"]["computed"]["status"] == "fail" and body["run"]["computed"]["keyup"] is None
    assert body["run"]["computed"]["source"] == "rx-matches-air"
    assert all("rx-matches-air" not in votes_of(body, n) for n in (1, 2, 3))  # it voted on the run, not on key-ups


def test_typed_input_reaches_the_test_after_a_retest(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path, seqs=(3, 4))
    summary = analyse(folder)[0]
    assert votes_of(read_tests(folder), 1)["rx-matches-air"]["verdict"] == "unrated"
    first = summary["keyups"][0]
    edit_run(
        folder,
        inputs=[
            {
                "step_uid": "rx#1",
                "bind": "keyup",
                "t": (first["t0"] + first["t1"]) / 2,
                "values": {"rx": "Good", "seq": "3"},
            }
        ],
    )
    worker.retest_run(folder, 2)
    found = votes_of(read_tests(folder, 2), 1)["rx-matches-air"]
    assert found["verdict"] == "pass" and found["reason"] == "what Radio B showed matches the air"
    edit_run(
        folder,
        inputs=[{"step_uid": "rx#1", "bind": "keyup", "t": (first["t0"] + first["t1"]) / 2, "values": {"seq": "8"}}],
    )
    worker.retest_run(folder, 3)
    assert votes_of(read_tests(folder, 3), 1)["rx-matches-air"]["verdict"] == "fail"


def test_superseded_keyups_cast_no_vote_and_are_invisible_to_the_run_helpers(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    summary = analyse(folder)[0]
    second = summary["keyups"][1]
    edit_run(folder, superseded=[{"attempt_uid": "s#1", "t_from": second["t0"] - 0.1, "t_to": second["t1"] + 0.1}])
    worker.retest_run(folder, 2)
    body = read_tests(folder, 2)
    assert body["keyups"]["2"] == {"verdict": None, "votes": [], "superseded": True}
    # key-up 3 compares with key-up 1 now: seq 2 is not 3 + 1
    third = votes_of(body, 3)["seq-increments"]
    assert third["refs"] == [1] and third["verdict"] == "warn"
    # two key-ups counted, not three: key-up 1 (nothing to compare with) is unrated, key-up 3 warns
    assert body["run"]["counts"] == {"pass": 0, "warn": 1, "fail": 0, "unrated": 1}
    # and a superseded key-up's failure never reaches the run verdict
    edit_run(folder, superseded=[{"attempt_uid": "s#1", "t_from": summary["keyups"][2]["t0"] - 0.1, "t_to": 99}])
    worker.retest_run(folder, 3)
    # only key-up 1 is left and it could not be compared: the run is unrated, not warn or fail
    assert read_tests(folder, 3)["run"]["computed"]["status"] == "unrated"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_tests_only_pass_carries_every_analyser_result_forward_byte_for_byte(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    analyse(folder)
    first = folder / "analysis" / "rev-1"
    names = ["detector.json", "levels.json", "spectra.json", "audio.json", "fsk2.json", "fsk4.json"]
    before = {name: digest(first / name) for name in names}
    clips = sorted(p.name for p in (first / "clips").iterdir())
    assert clips
    block = worker.retest_run(folder, 2, point=True)
    second = folder / "analysis" / "rev-2"
    assert block["current_rev"] == 2
    assert {name: digest(second / name) for name in names} == before
    assert sorted(p.name for p in (second / "clips").iterdir()) == clips
    assert (second / "spectra").is_dir() and not (second / ".scratch").exists()
    assert json.loads((second / "summary.json").read_text())["rev"] == 2
    assert read_tests(folder, 2)["run"]["computed"] == read_tests(folder, 1)["run"]["computed"]
    assert json.loads((folder / "run.json").read_text())["analysis"]["current_rev"] == 2


def test_retest_notes_a_changed_test_file_without_touching_analysers(tmp_path, analyse):
    folder, project = make_data_run(tmp_path)
    analyse(folder)
    (project / "tests" / "seq_increments.py").write_text(
        (project / "tests" / "seq_increments.py")
        .read_text()
        .replace('"warn", f"seq went back', '"fail", f"seq went back'),
        encoding="utf-8",
    )
    worker.retest_run(folder, 2)
    assert votes_of(read_tests(folder, 2), 3)["seq-increments"]["verdict"] == "fail"
    assert read_tests(folder, 2)["run"]["computed"]["status"] == "fail"


def test_retest_with_nothing_analysed_says_so(tmp_path, make_run):
    folder = make_run(np.zeros(20_000, np.uint8))
    with pytest.raises(ValueError, match="analyse the run first"):
        worker.retest_run(folder, 1)


def test_a_provisional_revision_runs_threshold_tests_only(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    size = (folder / "iq.u8").stat().st_size
    analyse(folder, upto_bytes=size - size % 2)
    body = read_tests(folder)
    assert body["provisional"] is True
    assert {item["id"] for item in body["skipped"]} == {"seq-increments", "rx-matches-air"}
    assert "seq-increments" not in votes_of(body, 2) and votes_of(body, 2)["send-decodes"]["verdict"] == "pass"
    worker.retest_run(folder, 2)  # a provisional revision stays provisional through a retest
    assert read_tests(folder, 2)["provisional"] is True


def test_an_aborted_run_keeps_its_computed_verdict_and_the_view_overlays_the_abort(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path, extra={"verdict": {"aborted": "Stopped by you"}})
    analyse(folder)
    computed = read_tests(folder)["run"]["computed"]
    assert computed["status"] == "warn"  # the tests' own answer is untouched
    view = verdicts.run_verdict_view(computed, json.loads((folder / "run.json").read_text())["verdict"])
    assert view["computed"]["status"] == "aborted" and view["computed"]["reason"] == "Stopped by you"


def test_a_free_run_with_no_tags_gets_only_the_tests_that_apply_everywhere(tmp_path, make_run, analyse):
    folder = make_run(IQ)
    with_project(folder, UV5R)
    analyse(folder)
    body = read_tests(folder)
    assert {v["source"] for v in body["keyups"]["1"]["votes"] if v["kind"] == "test"} == {
        "on-frequency"
    }  # voice/data tests need tags
    # on-frequency passes; the fsk_frame_timing analyser's own unrated ("no frame sync") does not outrank it
    assert body["keyups"]["1"]["verdict"]["verdict"] == "pass"


# -- the UV-5R fixture capture --------------------------------------------------------------------------------------


def test_on_the_uv5r_capture_the_voice_passes_and_the_dead_keyup_fails_with_its_reason(tmp_path, make_run, analyse):
    folder = make_run(IQ)
    project = copy_project(UV5R, tmp_path / "proj")
    shutil.rmtree(project / "analysers")
    edit_manifest(project, lambda m: m.update(analysers={}))
    with_project(folder, project)
    edit_run(folder, tags_timeline=[{"t": None, "wall": 1, "tags": {"kind": "voice", "radio": "A"}, "source": "x#1"}])
    summary = analyse(folder)[0]
    body = read_tests(folder)
    assert votes_of(body, 1)["voice-has-audio"]["verdict"] == "pass"
    dead = votes_of(body, 2)["voice-has-audio"]
    assert dead["verdict"] == "fail"
    assert (
        dead["reason"]
        == "needs levels.rms_dev_audio_hz >= 10; got levels.rms_dev_audio_hz = 2.23, levels.peak_dev_hz = 42.5"
    )
    assert dead["why"].startswith("Under 10 Hz RMS")
    assert body["keyups"]["2"]["verdict"] == {
        "verdict": "fail",
        "source": "voice-has-audio",
        "reason": dead["reason"],
        "sources": ["voice-has-audio"],
        "refs": [],
    }
    assert [row["verdict"]["status"] for row in summary["keyups"]] == ["pass", "fail"]
    assert body["run"]["computed"]["status"] == "fail" and body["run"]["computed"]["keyup"] == 2
    assert body["run"]["counts"] == {"pass": 1, "warn": 0, "fail": 1, "unrated": 0}


def test_the_worst_votes_refs_reach_the_keyup_and_run_verdicts(tmp_path, analyse):
    folder, _ = make_data_run(tmp_path)
    analyse(folder)
    body = read_tests(folder)
    assert body["keyups"]["3"]["verdict"]["refs"] == [2]
    assert body["run"]["computed"]["refs"] == [2]
    assert roll_up([Vote("a", "test", verdict="pass")])["refs"] == []
    assert roll_up([])["refs"] == []
