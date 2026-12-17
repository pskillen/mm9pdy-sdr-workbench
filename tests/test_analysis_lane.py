"""Reserve key-up edits and publish finished worker revisions through the lane."""

import json
from threading import Event
from unittest.mock import Mock

import pytest

from workbench.analysis import revs, worker
from workbench.analysis.keyup_edits import (
    EDIT_JOB,
    KeyupChange,
    KeyupChoiceJob,
    KeyupEdits,
    ManualEditsJob,
    ManualIdentity,
    ManualKeyup,
    SampleSpan,
)
from workbench.server import analysis_lane
from workbench.server.analysis_lane import AnalysisLane, EditSubmissionError
from workbench.store.export import write_export
from workbench.store.runs import RunStore

SPAN = SampleSpan(segment=0, start=0, stop=2400)
MANUAL = ManualKeyup(id="marked", span=SPAN)
SAVED = KeyupEdits(manual=(MANUAL,))


def stage(ref, revision):
    return revs.write_rev(
        ref.dir,
        revision,
        {"summary.json": {"rev": revision, "keyups": []}, "detector.json": {"values": {"seconds": 1}}},
        provisional=False,
        upto_bytes=None,
    )


@pytest.fixture
def run(tmp_path):
    store = RunStore(tmp_path, disk_cap_bytes=100_000)
    ref = store.create("project", "free", {})
    stage(ref, 1)
    analysis = revs.analysis_block(ref.dir, 1, provisional=False, upto_bytes=None, threshold_db=17.0)
    store.update(ref, state="stopped", analysis=analysis, keyup_edits=SAVED.model_dump(mode="json"))
    write_export(ref.dir, 1)
    return store, ref


@pytest.fixture
def lane(run, monkeypatch):
    store, _ = run
    hub = Mock()
    lane = AnalysisLane(store, hub)
    monkeypatch.setattr(lane, "_reap_orphans", lambda: None)
    yield lane
    lane.shutdown()


def choice(lane, ref, base_rev=1):
    return lane.submit_keyup_choices(
        ref, KeyupChoiceJob(base_rev=base_rev, changes=(KeyupChange(number=1, analyser="fm"),))
    )


def test_rejects_a_stale_or_unfinished_base(run, lane):
    store, ref = run
    with pytest.raises(EditSubmissionError) as error:
        choice(lane, ref, base_rev=2)
    assert error.value.reason == "stale"
    record = store.read(ref)
    for fields in (
        {"state": "recording"},
        {"analysis": record["analysis"] | {"provisional": True}},
        {"analysis": record["analysis"] | {"upto_bytes": 2400}},
    ):
        store.update(ref, **fields)
        with pytest.raises(EditSubmissionError) as error:
            choice(lane, ref)
        assert error.value.reason == "unfinished"
        store.update(ref, **record)
    assert not lane.is_busy(ref)


def test_rejects_edit_while_ordinary_analysis_waits(run, lane):
    _, ref = run
    lane.request(ref)
    with pytest.raises(EditSubmissionError) as error:
        choice(lane, ref)
    assert error.value.reason == "busy"


def test_competing_edit_and_later_ordinary_requests_keep_pending_edit(run, lane):
    _, ref = run
    reserved = choice(lane, ref)
    with pytest.raises(EditSubmissionError) as error:
        lane.submit_manual_edits(ref, base_rev=1, edits=SAVED)
    assert error.value.reason == "busy"
    assert lane.request(ref, only="fm") is lane.retest(ref) is reserved


def test_enqueue_failure_releases_the_reservation(run, lane):
    store, ref = run
    before = store.path(ref, "run.json").read_bytes()
    lane.hub.publish_state.side_effect = RuntimeError("Hub stopped")
    with pytest.raises(EditSubmissionError) as error:
        choice(lane, ref)
    assert error.value.reason == "unavailable"
    assert not lane.is_busy(ref)
    assert store.path(ref, "run.json").read_bytes() == before
    lane.hub.publish_state.side_effect = None
    assert choice(lane, ref).edit == KeyupChoiceJob(base_rev=1, changes=(KeyupChange(number=1, analyser="fm"),))


class FakeProcess:
    def __init__(self, messages, status):
        self.stdout = [json.dumps(message) for message in messages]
        self.status = status

    def wait(self):
        return self.status


def worker_done(ref, revision, edits):
    stage(ref, revision)
    analysis = revs.analysis_block(ref.dir, revision, provisional=False, upto_bytes=None, threshold_db=17)
    return {"phase": "done", "analysis": analysis, "keyup_edits": edits.model_dump(mode="json"), "keyups": 0}


def revision_bytes(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize("manual", [False, True])
def test_success_commits_pointer_and_edits_together_before_export(run, lane, monkeypatch, manual):
    store, ref = run
    original = revision_bytes(revs.rev_dir(ref.dir, 1))
    proposed = KeyupEdits() if manual else SAVED.choose(ManualIdentity(id=MANUAL.id), "fm")
    record_path = store.path(ref, "run.json")
    before = record_path.read_bytes()
    handle = lane.submit_manual_edits(ref, base_rev=1, edits=proposed) if manual else choice(lane, ref)

    def popen(argv, **kwargs):
        assert "--no-point" in argv
        assert float(argv[argv.index("--threshold-db") + 1]) == 17
        assert EDIT_JOB.validate_json(argv[argv.index("--keyup-edit") + 1]) == handle.edit
        assert record_path.read_bytes() == before
        return FakeProcess([worker_done(ref, 2, proposed)], 0)

    monkeypatch.setattr(analysis_lane.subprocess, "Popen", popen)
    modify = Mock(wraps=store.modify)
    monkeypatch.setattr(store, "modify", modify)
    refreshed = []

    def export(folder, revision):
        assert modify.call_count == 1
        record = store.read(ref)
        assert record["analysis"]["current_rev"] == revision == 2
        assert KeyupEdits.from_record(record) == proposed
        refreshed.append(revision)
        return write_export(folder, revision)

    monkeypatch.setattr(analysis_lane, "write_export", export)
    lane._run(handle)
    assert refreshed == [2]
    assert (ref.dir / "export" / "results.json").is_file()
    assert revision_bytes(revs.rev_dir(ref.dir, 1)) == original
    lane.hub.publish.assert_called_with(
        "results",
        {
            "run": {"project": ref.project, "id": ref.id},
            "rev": 2,
            "keyups": 0,
            "provisional": False,
            "changed": ["detector", "levels", "spectra", "audio", "fsk2", "tests"],
        },
    )


def test_failed_active_worker_and_restart_leave_the_base_retriable(run, lane, monkeypatch):
    store, ref = run
    analysis = store.read(ref)["analysis"]
    store.update(ref, analysis=analysis | {"revs": []})
    before = store.path(ref, "run.json").read_bytes()
    export = revision_bytes(ref.dir / "export")
    started, finish, failed = Event(), Event(), Event()
    proposed = SAVED.choose(ManualIdentity(id=MANUAL.id), "fm")

    def fail_after_staging(*args, **kwargs):
        staged = worker_done(ref, 2, proposed)
        started.set()
        assert finish.wait(5)
        return FakeProcess([staged], 1)

    def observe(event, body):
        if event == "job" and body["status"] == "error":
            failed.set()

    monkeypatch.setattr(analysis_lane.subprocess, "Popen", fail_after_staging)
    lane.hub.publish.side_effect = observe
    choice(lane, ref)
    lane.start()
    try:
        assert started.wait(5)
        with pytest.raises(EditSubmissionError) as error:
            choice(lane, ref)
        assert error.value.reason == "busy"
    finally:
        finish.set()
    assert failed.wait(5)
    assert store.path(ref, "run.json").read_bytes() == before
    assert revision_bytes(ref.dir / "export") == export
    lane.shutdown()
    assert not lane.is_busy(ref)
    with pytest.raises(EditSubmissionError) as error:
        choice(lane, ref)
    assert error.value.reason == "unavailable"

    restarted = AnalysisLane(store, Mock())
    monkeypatch.setattr(
        analysis_lane.subprocess, "Popen", lambda *args, **kwargs: FakeProcess([worker_done(ref, 3, proposed)], 0)
    )
    restarted._run(choice(restarted, ref))
    assert revs.current(ref.dir) == 3
    assert KeyupEdits.from_record(store.read(ref)) == proposed
    assert revs.rev_dir(ref.dir, 1).is_dir()
    assert not revs.rev_dir(ref.dir, 2).exists()
    restarted.shutdown()


def test_staged_edit_cannot_publish_after_shutdown(run, lane, monkeypatch):
    store, ref = run
    before = store.path(ref, "run.json").read_bytes()
    handle = choice(lane, ref)

    def wait(job, process):
        done = worker_done(ref, 2, KeyupEdits())
        lane.shutdown()
        return done, None

    monkeypatch.setattr(analysis_lane.subprocess, "Popen", lambda *args, **kwargs: FakeProcess([], 0))
    monkeypatch.setattr(lane, "_wait_for_worker", wait)
    with pytest.raises(EditSubmissionError, match="stopped before saving"):
        lane._run(handle)
    assert store.path(ref, "run.json").read_bytes() == before


def test_staged_edit_cannot_overwrite_a_changed_pointer(run, lane, monkeypatch):
    store, ref = run
    handle = choice(lane, ref)
    export = revision_bytes(ref.dir / "export")

    def popen(*args, **kwargs):
        done = worker_done(ref, 2, KeyupEdits())
        stage(ref, 3)
        store.update(ref, analysis=revs.analysis_block(ref.dir, 3, provisional=False, upto_bytes=None, threshold_db=10))
        return FakeProcess([done], 0)

    monkeypatch.setattr(analysis_lane.subprocess, "Popen", popen)
    with pytest.raises(EditSubmissionError) as error:
        lane._run(handle)
    assert error.value.reason == "stale"
    assert revs.current(ref.dir) == 3
    assert KeyupEdits.from_record(store.read(ref)) == SAVED
    assert revision_bytes(ref.dir / "export") == export


def test_worker_cli_dispatches_typed_edits_without_pointing(tmp_path, monkeypatch):
    targeted = Mock()
    full = Mock()
    monkeypatch.setattr(worker.os, "nice", Mock())
    monkeypatch.setattr(worker, "analyse_keyups", targeted)
    monkeypatch.setattr(worker, "analyse_run", full)
    block = {"meshcore": [{"name": "home", "key_env": "TEST_MESH_KEY"}], "meshcore_hashtags": ["#scotland"]}
    args = [str(tmp_path), "--rev", "4", "--no-point", "--threshold-db", "17", "--mesh-keys", json.dumps(block)]
    edit = KeyupChoiceJob(base_rev=3, changes=(KeyupChange(number=2, analyser=None),))
    assert worker.main([*args, "--keyup-edit", edit.model_dump_json()]) == 0
    targeted.assert_called_once_with(
        tmp_path,
        4,
        edit=edit,
        data_dir=None,
        point=False,
        export=False,
        plugin_memory_bytes=None,
        voice_decoders={},
        mesh_key_block=block,
    )
    manual = ManualEditsJob(base_rev=3, edits=SAVED)
    assert worker.main([*args, "--keyup-edit", manual.model_dump_json()]) == 0
    assert full.call_args.args == (tmp_path, 4)
    options = full.call_args.kwargs
    assert options["edits"] == SAVED
    assert options["base_rev"] == 3
    assert options["threshold_db"] == 17
    assert options["mesh_key_block"] == block
    assert options["point"] is options["export"] is False
