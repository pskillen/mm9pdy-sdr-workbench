import json

import numpy as np
import pytest

from workbench.analysis import bind, worker
from workbench.sdk import synthetic
from workbench.store import export


@pytest.fixture
def scene(make_run):
    """A run folder holding the demo scene: a voice key-up, then a data frame, then quiet."""
    iq = synthetic.demo_iq(240_000, 50_000)
    quiet = synthetic.noise(2, fs=240_000, sigma=1.2, seed=5)
    return make_run(np.concatenate([iq, quiet]))


def write_record(folder, **keys):
    record = json.loads((folder / "run.json").read_text())
    record.update(keys)
    (folder / "run.json").write_text(json.dumps(record))


def test_a_free_run_binds_only_its_marker():
    record = {"marks": [{"t": 1.0, "label": "Voice"}]}
    assert bind.bind_keyup(record, 2.0, 3.0) == {
        "tags": {},
        "step": None,
        "marker": "Voice",
        "superseded": False,
        "input": {},
    }
    assert bind.bind_keyup({}, 2.0, 3.0)["marker"] is None


def test_summary_keyups_carry_tags_step_marker_superseded_and_input(scene, analyse):
    plain = analyse(scene)[0]["keyups"]  # the run as it is: nothing bound
    assert plain[0]["tags"] == {} and plain[0]["step"] is None and plain[0]["superseded"] is False
    t0, t1 = plain[0]["t0"], plain[0]["t1"]
    mid = (t0 + t1) / 2
    write_record(
        scene,
        marks=[{"t": 0.0, "label": "Start", "key": "1", "nonce": "a"}],
        tags_timeline=[
            {"t": None, "wall": 1, "tags": {"radio": "A"}, "source": "tx#1"},
            {"t": t1 + 0.01, "wall": 2, "tags": {"radio": "B", "kind": "data"}, "source": "marker:2"},
        ],
        steps=[
            {"uid": "tx#1", "status": "done", "t_start": None},
            {"uid": "go#1", "status": "overridden", "t_start": 0.0, "t_end": 0.5},
            {"uid": "go#2", "status": "active", "t_start": 0.5, "t_end": None},
        ],
        superseded=[{"attempt_uid": "go#1", "t_from": 0.0, "t_to": 0.5}],
        inputs=[
            {"step_uid": "i#1", "bind": "keyup", "t": mid, "values": {"rx": "Good"}},
            {"step_uid": "i#2", "bind": "run", "t": None, "values": {"halves": 3}},
        ],
    )
    summary = analyse(scene, rev=2)[0]
    row = summary["keyups"][0]
    assert row["tags"] == {"radio": "A"}  # B came after it started
    assert row["marker"] == "Start" and row["input"] == {"rx": "Good"}
    assert row["step"] in ("go#1", "go#2")
    assert all("tags" in k and "superseded" in k for k in summary["keyups"])
    later = summary["keyups"][1]
    assert later["tags"] == {"radio": "B", "kind": "data"} and later["input"] == {}

    # A restore un-marks the superseded key-up, if that is where it started.
    if row["t0"] < 0.5:
        assert row["superseded"] is True
        write_record(scene, restored=[row["t0"]])
        assert analyse(scene, rev=3)[0]["keyups"][0]["superseded"] is False


def test_an_input_names_a_time_so_a_different_numbering_still_finds_its_keyup():
    record = {"inputs": [{"bind": "keyup", "t": 5.0, "values": {"rx": "Bad"}}]}
    assert bind.bind_keyup(record, 4.0, 6.0)["input"] == {"rx": "Bad"}  # whatever number this key-up has
    assert bind.bind_keyup(record, 6.1, 7.0)["input"] == {}
    assert bind.bind_keyup({"inputs": [{"bind": "run", "t": None, "values": {"a": 1}}]}, 0, 9)["input"] == {}


def test_the_bandwidth_tag_sets_the_channel_width_each_keyup_is_measured_in(scene, monkeypatch):
    seen = []
    real = worker.levels.run

    def spy(det, keyup, iq, **options):
        seen.append(options.get("bandwidth_hz"))
        return real(det, keyup, iq, **options)

    monkeypatch.setattr(worker.levels, "run", spy)
    write_record(
        scene,
        tags_timeline=[{"t": None, "wall": 1, "tags": {"bandwidth": 25000}, "source": "x#1"}],
        steps=[],
    )
    worker.analyse_run(scene, 1, only="levels")
    assert seen and set(seen) == {25000.0}
    assert bind.bandwidth_hz({"bandwidth": 12500}) == 12500.0
    assert bind.bandwidth_hz({"bandwidth": "wide"}) is None and bind.bandwidth_hz({"bandwidth": True}) is None
    assert bind.bandwidth_hz({}) is None and bind.bandwidth_hz({"bandwidth": 0}) is None


def test_export_gains_step_superseded_and_input_columns_only_for_timeline_runs(scene, analyse):
    analyse(scene)
    assert "superseded" not in (scene / "export" / "keyups.csv").read_text().splitlines()[0]
    write_record(
        scene,
        tags_timeline=[{"t": None, "wall": 1, "tags": {"radio": "A"}, "source": "tx#1"}],
        steps=[{"uid": "go#1", "status": "active", "t_start": 0.0, "t_end": None}],
        inputs=[{"step_uid": "i#1", "bind": "keyup", "t": 0.5, "values": {"rx": "Good"}}],
    )
    analyse(scene, rev=2)
    lines = (scene / "export" / "keyups.csv").read_text().splitlines()
    header = lines[0].split(",")
    assert {"step", "superseded", "tag_radio", "input_rx"} <= set(header)
    results = json.loads((scene / "export" / "results.json").read_text())
    first = results["keyups"][0]
    assert first["tags"] == {"radio": "A"} and first["step"] == "go#1" and first["superseded"] is False
    assert export.EXPORT_NAMES  # the file list is unchanged
