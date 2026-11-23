"""Results written by an action (the DM32 `rx_chain` shape): the file's checks, pick-up into analysis revisions, tests,
verdicts, key-up binding, errors, carrying forward, Redo, and `sdr-workbench validate --results`."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from plugin_helpers import IQ, with_project
from project_helpers import DM32, copy_project, edit_manifest
from test_tests_eval import edit_run, read_tests

from workbench.analysis import external, revs, worker
from workbench.cli import main as cli

FAKE = Path(__file__).parent / "fixtures" / "bin" / "fake_rx_chain.py"
EXAMPLE = Path(__file__).parent.parent / "docs" / "reference" / "examples" / "rx_chain.json"
SOURCE = "rx_chain (action, step rxchain)"


def write_results(folder: Path, *flags: str, mode: str = "good") -> subprocess.CompletedProcess:
    """Run the fake tool the way the action would, writing into the run folder."""
    return subprocess.run(
        [sys.executable, str(FAKE), "--out", str(folder / "results" / "rx_chain.json"), "--mode", mode, *flags],
        capture_output=True,
        text=True,
        check=False,
    )


def step(folder: Path, *, uid="rxchain#1", status="ok", code=0, started=100.0, ended=110.0, path=None, log=True):
    """A finished results-action step, as the run engine writes it into `run.json`."""
    if log:
        (folder / "actions").mkdir(exist_ok=True)
        (folder / "actions" / f"{uid}.log").write_text(
            "fake rx_chain: reading the pull\nboom happened\n", encoding="utf-8"
        )
    return {
        "uid": uid,
        "step_id": uid.split("#")[0],
        "status": "done" if status == "ok" else "failed",
        "t_start": 1.0,
        "action": {
            "id": "rx-chain",
            "kind": "action",
            "status": status,
            "argv": [sys.executable, str(FAKE), "--out", "x"],
            "cwd": str(folder),
            "started": started,
            "ended": ended,
            "exit": code,
            "log": f"actions/{uid}.log",
            "results": {"name": "rx_chain", "path": path or str(folder / "results" / "rx_chain.json")},
        },
    }


@pytest.fixture
def dm32(tmp_path, make_run):
    """A run of the UV-5R capture (two key-ups) under the DM32 project, with its typed run input."""
    folder = make_run(IQ)
    project = copy_project(DM32, tmp_path / "proj")
    with_project(folder, project)
    edit_run(
        folder,
        steps=[],
        timeline={"id": "rxa"},
        inputs=[{"step_uid": "res#1", "bind": "run", "t": None, "values": {"halves": 12, "restore": "ok"}}],
    )
    return folder


def analyse(folder: Path, rev: int, *, tests_only: bool = False):
    if tests_only:
        worker.retest_run(folder, rev)
    else:
        worker.analyse_run(folder, rev)
    root = folder / "analysis" / f"rev-{rev}"
    return json.loads((root / "summary.json").read_text(encoding="utf-8")), read_tests(folder, rev)


def with_steps(folder: Path, *steps: dict) -> None:
    edit_run(folder, steps=list(steps))


def ext_record(folder: Path, rev: int, name="rx_chain") -> dict:
    return json.loads((folder / "analysis" / f"rev-{rev}" / "external" / f"{name}.json").read_text(encoding="utf-8"))


def run_votes(tests: dict) -> dict:
    return {f"{v['source']}#{i}": v for i, v in enumerate(tests["run"]["votes"])}


def vote(tests: dict, source: str) -> dict:
    return next(v for v in tests["run"]["votes"] if v["source"] == source)


# -- a good file ---------------------------------------------------------------------------------------------------


def test_a_good_file_becomes_a_card_in_the_next_revision(dm32):
    assert write_results(dm32, "--picture", "rx_chain/A1-80/hf.png").returncode == 0
    with_steps(dm32, step(dm32))
    summary, _ = analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "ok" and record["name"] == "rx_chain" and record["source"] == "action"
    assert record["producer"] == {"name": "rx_chain", "version": "0.4.0"} and record["version"] == "0.4.0"
    assert record["values"]["corner_hz"] == 240 and record["units"]["corner_hz"] == "Hz"
    assert record["series"][0]["name"] == "H(f)" and record["series"][0]["x_unit"] == "Hz"
    assert record["action"]["step"] == "rxchain" and record["action"]["exit"] == 0
    assert record["action"]["argv"][0] == sys.executable
    assert [(f["path"], f["kind"]) for f in record["files"]] == [("rx_chain/A1-80/hf.png", "image")]
    assert record["files"][0]["size"] > 0 and record["files"][0]["mtime_ns"] > 0
    assert len(record["sha256"]) == 64
    assert summary["external"]["rx_chain"] == {
        "status": "ok",
        "step": "rxchain",
        "scope": "run",
        "producer": {"name": "rx_chain", "version": "0.4.0"},
        "verdict": {"status": "pass", "reason": "0 miss"},
        "error": None,
    }


def test_the_dm32_tests_vote_from_the_results_and_the_checks_vote_on_the_run(dm32):
    write_results(dm32)
    with_steps(dm32, step(dm32))
    _, tests = analyse(dm32, 1)
    assert vote(tests, "no-misses")["verdict"] == "pass"
    assert vote(tests, "no-misses")["reads"] == ["rx_chain"]
    assert vote(tests, "hp-corner")["verdict"] == "pass"
    assert vote(tests, "halves")["verdict"] == "pass" and vote(tests, "restore-ok")["verdict"] == "pass"
    own = [v for v in tests["run"]["votes"] if v["source"] == SOURCE]
    assert [(v["kind"], v["verdict"]) for v in own] == [("analyser", "pass")] * 3  # two checks and the verdict
    assert own[0]["reason"].startswith("corner: 240 Hz")
    assert tests["run"]["computed"]["status"] == "pass"


def test_a_failing_check_decides_the_run_with_the_action_as_its_source(dm32):
    write_results(dm32, "--misses", "1")
    with_steps(dm32, step(dm32))
    _, tests = analyse(dm32, 1)
    assert vote(tests, "no-misses")["verdict"] == "fail"
    assert vote(tests, "no-misses")["reason"] == "needs rx_chain.misses == 0; got rx_chain.misses = 1"
    computed = tests["run"]["computed"]
    assert computed["status"] == "fail"
    assert computed["source"] in ("no-misses", SOURCE)
    assert SOURCE in computed["sources"] or computed["source"] == SOURCE
    assert computed["sources"].count(SOURCE) <= 1  # one source once, however many of its checks failed


def test_hp_corner_fails_on_the_order_and_the_corner(dm32):
    write_results(dm32)
    with_steps(dm32, step(dm32))
    path = dm32 / "results" / "rx_chain.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["values"].update(corner_hz=420, order=2)
    path.write_text(json.dumps(body), encoding="utf-8")
    _, tests = analyse(dm32, 1)
    assert vote(tests, "hp-corner")["verdict"] == "fail"
    assert "rx_chain.corner_hz = 420" in vote(tests, "hp-corner")["reason"]


def test_an_analysers_unrated_check_counts_only_when_nothing_else_judged(dm32):
    write_results(dm32)
    path = dm32 / "results" / "rx_chain.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["checks"] = [{"id": "later", "status": "unrated", "reason": "needs the other half"}]
    del body["verdict"]
    path.write_text(json.dumps(body), encoding="utf-8")
    with_steps(dm32, step(dm32))
    _, tests = analyse(dm32, 1)
    assert tests["run"]["computed"]["status"] == "pass"  # the DM32 tests judged: pass beats an analyser's unrated
    edit_manifest(
        dm32.parent / "proj", lambda m: m.update(tests=[])
    )  # the snapshot is what a run reads: no tests at all now
    record = json.loads((dm32 / "run.json").read_text(encoding="utf-8"))
    record["project_snapshot"]["manifest"]["tests"] = []
    (dm32 / "run.json").write_text(json.dumps(record), encoding="utf-8")
    _, tests = analyse(dm32, 2)
    assert tests["run"]["computed"]["status"] == "unrated"
    assert tests["run"]["computed"]["reason"] == "later: needs the other half"


# -- key-ups -------------------------------------------------------------------------------------------------------


def test_a_keyup_value_binds_to_the_keyup_that_covers_its_time(dm32):
    first = analyse_rows(dm32)[0]
    middle = round((first["t0"] + first["t1"]) / 2, 3)
    write_results(dm32, "--keyup-t", str(middle))
    with_steps(dm32, step(dm32))

    def add(manifest):
        manifest["tests"].append({"id": "lsf", "kind": "threshold", "pass": "rx_chain.lsf_ok == true"})

    record = json.loads((dm32 / "run.json").read_text(encoding="utf-8"))
    add(record["project_snapshot"]["manifest"])
    (dm32 / "run.json").write_text(json.dumps(record), encoding="utf-8")
    summary, tests = analyse(dm32, 2)
    rows = {row["n"]: row for row in summary["keyups"]}
    assert rows[first["n"]]["external"] == {"rx_chain": {"lsf_ok": True}}
    assert all("external" not in row for n, row in rows.items() if n != first["n"])
    bound = next(v for v in tests["keyups"][str(first["n"])]["votes"] if v["source"] == "lsf")
    assert bound["verdict"] == "pass"
    other = next(n for n in rows if n != first["n"])
    unbound = next(v for v in tests["keyups"][str(other)]["votes"] if v["source"] == "lsf")
    assert unbound["verdict"] == "unrated" and "rx_chain has no value 'lsf_ok' here" in unbound["reason"]


def analyse_rows(folder: Path) -> list[dict]:
    worker.analyse_run(folder, 1)
    return json.loads((folder / "analysis" / "rev-1" / "summary.json").read_text(encoding="utf-8"))["keyups"]


def test_bind_keyups_takes_the_final_keyup_over_the_time_and_the_later_entry():
    rows = [
        {"n": 1, "t0": 1.0, "t1": 2.0},
        {"n": 2, "t0": 3.0, "t1": 4.0, "superseded": True},
        {"n": 3, "t0": 5.0, "t1": 6.0},
    ]
    result = {
        "keyups": [
            {"t": 1.5, "values": {"a": 1}},
            {"t": 1.9, "values": {"a": 2, "b": 3}},
            {"t": 3.5, "values": {"a": 9}},  # a set-aside key-up takes nothing
            {"t": 2.5, "values": {"a": 9}},  # between key-ups: nothing
            {"t": 5.0, "values": {"c": True}},  # the edge counts
        ]
    }
    assert external.bind_keyups(result, rows) == {1: {"a": 2, "b": 3}, 3: {"c": True}}


# -- errors --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("none", "wrote no results file at results/rx_chain.json"),
        ("big", "limit is 2097152 (2 MB)"),
        ("bad-schema", "does not match the schema: $ is missing 'producer'"),
        ("nan", "NaN is not allowed in JSON"),
    ],
)
def test_a_missing_oversize_or_bad_file_gives_an_error_card_with_the_reason_and_the_output(dm32, mode, reason):
    assert write_results(dm32, mode=mode).returncode == 0
    with_steps(dm32, step(dm32))
    summary, tests = analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "error" and reason in record["error"]
    assert record["tail"] == ["fake rx_chain: reading the pull", "boom happened"]
    assert summary["external"]["rx_chain"]["status"] == "error"
    errored = [v for v in tests["run"]["votes"] if v["source"] == SOURCE]
    errored = [
        v for v in errored if v["status"] == "error"
    ]  # the other vote is the unrated one (no verdict from the tool)
    assert len(errored) == 1 and reason in errored[0]["reason"]
    assert vote(tests, "no-misses")["verdict"] == "unrated"
    assert vote(tests, "no-misses")["reason"].endswith("rx_chain errored")
    assert tests["run"]["errors"]["analysers"] >= 1


def test_a_path_outside_the_run_folder_is_an_error_and_nothing_outside_is_read(dm32, tmp_path):
    secret = tmp_path / "outside.json"
    secret.write_text(json.dumps({"schema": "sdr-workbench.results/1", "producer": {"name": "x"}}), encoding="utf-8")
    for path in (str(secret), str(dm32 / ".." / "outside.json"), "/etc/hostname"):
        with_steps(dm32, step(dm32, path=path))
        analyse(dm32, revs.next_rev(dm32))
        record = ext_record(dm32, revs.next_rev(dm32) - 1)
        assert record["status"] == "error", path
        assert "outside the run's folder" in record["error"], path


def test_a_symbolic_link_to_a_file_outside_the_run_is_refused(dm32, tmp_path):
    outside = tmp_path / "elsewhere.json"
    outside.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    (dm32 / "results").mkdir()
    (dm32 / "results" / "rx_chain.json").symlink_to(outside)
    with_steps(dm32, step(dm32))
    analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "error" and "outside the run's folder" in record["error"]
    folder_link = dm32 / "linked"
    folder_link.symlink_to(tmp_path, target_is_directory=True)
    with_steps(dm32, step(dm32, path=str(folder_link / "elsewhere.json")))
    analyse(dm32, 2)
    assert ext_record(dm32, 2)["status"] == "error"


def test_a_failed_action_is_an_error_with_its_exit_code_even_if_it_wrote_a_file(dm32):
    write_results(dm32, mode="fail")
    with_steps(dm32, step(dm32, status="failed", code=3))
    _, tests = analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "error" and record["error"] == "rx_chain exited with code 3"
    assert record["action"]["exit"] == 3 and record["tail"][-1] == "boom happened"
    assert vote(tests, "no-misses")["reason"].endswith("rx_chain errored")


def test_a_step_that_never_ran_says_rx_chain_did_not_run(dm32):
    skipped = step(dm32, status="aborted", code=None, log=False)
    skipped["action"]["ended"] = None
    with_steps(dm32, skipped)
    summary, tests = analyse(dm32, 1)
    assert not (dm32 / "analysis" / "rev-1" / "external").exists()
    assert summary["external"] == {"rx_chain": {"status": "did_not_run", "step": None}}
    assert vote(tests, "no-misses")["verdict"] == "unrated"
    assert vote(tests, "no-misses")["reason"] == "needs rx_chain.misses; rx_chain did not run"
    assert vote(tests, "hp-corner")["reason"].endswith("rx_chain did not run")
    assert tests["run"]["computed"]["status"] == "unrated"  # a test that could not judge never counts as a pass
    assert not [v for v in tests["run"]["votes"] if v["source"] == SOURCE]  # nothing of its own to say


def test_a_run_of_a_timeline_that_never_uses_the_action_gets_no_did_not_run_card(dm32):
    edit_run(dm32, timeline={"id": "other"}, steps=[])
    summary, tests = analyse(dm32, 1)
    assert summary["external"] == {}  # the page shows no card for it
    assert vote(tests, "no-misses")["reason"].endswith("rx_chain did not run")  # but a test that reads it says so


def test_files_outside_the_run_are_dropped_with_a_note(dm32):
    write_results(dm32, mode="escape")
    with_steps(dm32, step(dm32))
    analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "ok" and record["files"] == []
    assert any("not inside the run's folder" in note for note in record["notes"])


# -- carrying forward, Re-analyse and Redo ----------------------------------------------------------------------------


def test_reanalyse_and_retest_keep_the_result_and_never_read_the_file_again(dm32):
    write_results(dm32)
    with_steps(dm32, step(dm32))
    analyse(dm32, 1)
    first = ext_record(dm32, 1)
    path = dm32 / "results" / "rx_chain.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["values"]["misses"] = 5
    path.write_text(json.dumps(body), encoding="utf-8")  # changed on disk after the action finished
    analyse(dm32, 2, tests_only=True)
    assert ext_record(dm32, 2) == first
    analyse(dm32, 3)  # Re-analyse: every analyser again, the action not
    assert ext_record(dm32, 3) == first
    assert vote(read_tests(dm32, 3), "no-misses")["verdict"] == "pass"


def test_redo_runs_the_action_again_and_the_newer_file_wins(dm32):
    write_results(dm32)
    with_steps(dm32, step(dm32))
    analyse(dm32, 1)
    write_results(dm32, "--misses", "2")
    with_steps(dm32, step(dm32), step(dm32, uid="rxchain#2", started=200.0, ended=210.0))
    _, tests = analyse(dm32, 2, tests_only=True)
    record = ext_record(dm32, 2)
    assert record["values"]["misses"] == 2 and record["action"]["uid"] == "rxchain#2"
    assert vote(tests, "no-misses")["verdict"] == "fail"


def test_a_redo_that_did_not_finish_leaves_the_earlier_result(dm32):
    write_results(dm32)
    aborted = step(dm32, uid="rxchain#2", status="aborted", code=None, log=False)
    with_steps(dm32, step(dm32), aborted)
    analyse(dm32, 1)
    assert ext_record(dm32, 1)["action"]["uid"] == "rxchain#1"


def test_an_old_revision_is_not_changed_by_a_new_one(dm32):
    write_results(dm32, "--misses", "1")
    with_steps(dm32, step(dm32))
    analyse(dm32, 1)
    before = (dm32 / "analysis" / "rev-1" / "external" / "rx_chain.json").read_bytes()
    write_results(dm32)
    with_steps(dm32, step(dm32), step(dm32, uid="rxchain#2", started=200.0, ended=210.0))
    analyse(dm32, 2, tests_only=True)
    assert (dm32 / "analysis" / "rev-1" / "external" / "rx_chain.json").read_bytes() == before
    assert os.path.exists(dm32 / "analysis" / "rev-2" / "external" / "rx_chain.json")


# -- the loader ----------------------------------------------------------------------------------------------------


def test_the_loader_is_bounded_and_names_what_is_wrong(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "r.json").write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "rx_chain" / "A1-80").mkdir(parents=True)
    ok = external.load_results_file(str(folder / "r.json"), folder)
    assert not isinstance(ok, external.Error) and ok["producer"]["name"] == "rx_chain"
    assert ok["files"] == []  # the picture does not exist
    assert any("hf.png" in note for note in ok["notes"])
    assert isinstance(external.load_results_file("results/none.json", folder), external.Error)
    assert external.load_results_file("../x.json", folder).reason.startswith("The results path is outside")
    assert external.load_results_file("", folder).reason.startswith("The results path is outside")
    (folder / "deep.json").write_text("[" * 100_000, encoding="utf-8")
    assert (
        "nested too deeply" in external.load_results_file("deep.json", folder).reason
        or "not valid JSON" in external.load_results_file("deep.json", folder).reason
    )
    (folder / "latin.json").write_bytes(b"\xff\xfe{")
    assert "UTF-8" in external.load_results_file("latin.json", folder).reason
    (folder / "dir.json").mkdir()
    assert "not a plain file" in external.load_results_file("dir.json", folder).reason


def test_a_picture_with_script_is_not_shown(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "bad.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>', encoding="utf-8"
    )
    (folder / "good.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    (folder / "data.csv").write_text("a,b\n", encoding="utf-8")
    (folder / "r.json").write_text(
        json.dumps(
            {
                "schema": "sdr-workbench.results/1",
                "producer": {"name": "t"},
                "files": ["bad.svg", "good.svg", "data.csv"],
            }
        ),
        encoding="utf-8",
    )
    found = external.load_results_file("r.json", folder)
    assert [(f["path"], f["kind"]) for f in found["files"]] == [("good.svg", "image"), ("data.csv", "file")]
    assert any("bad.svg" in note for note in found["notes"])


def test_the_limits_are_those_of_an_analyser(tmp_path):
    base = {"schema": "sdr-workbench.results/1", "producer": {"name": "t"}}
    bad = {
        "a value that is a list": {**base, "values": {"x": [1]}},
        "a long string": {**base, "values": {"x": "y" * 201}},
        "too many points": {**base, "series": [{"name": "s", "y": [0] * 20_001, "x": [0] * 20_001}]},
        "an x without a y of the same length": {**base, "series": [{"name": "s", "unit": "", "x": [1], "y": [1, 2]}]},
        "too many series": {**base, "series": [{"name": "s", "t0": 0, "dt": 1, "y": [1]}] * 21},
        "a check with a bad id": {**base, "checks": [{"id": "has space", "status": "pass"}]},
        "an unknown key": {**base, "extra": 1},
        "the wrong schema": {**base, "schema": "sdr-workbench.results/2"},
        "a keyup without t": {**base, "keyups": [{"values": {}}]},
    }
    for label, document in bad.items():
        found, problems = external.check_text(json.dumps(document).encode())
        assert found is None and problems, label
    found, problems = external.check_text(
        json.dumps({**base, "series": [{"name": "s", "t0": 0, "dt": 1, "y": [1]}]}).encode()
    )
    assert problems == [] and found["series"][0]["dt"] == 1


# -- sdr-workbench validate --results -------------------------------------------------------------------------------


def test_validate_results_passes_the_documented_example(capsys):
    assert cli(["validate", "--results", str(EXAMPLE)]) == 0
    assert "valid results file" in capsys.readouterr().out


def test_validate_results_lists_each_problem_with_its_json_path(tmp_path, capsys):
    body = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    body["checks"][1]["status"] = "great"
    body["values"]["corner_hz"] = [1]
    del body["producer"]
    target = tmp_path / "bad.json"
    target.write_text(json.dumps(body), encoding="utf-8")
    assert cli(["validate", "--results", str(target)]) == 1
    out = capsys.readouterr().out
    assert "$.checks[1].status: must be one of pass, warn, fail, unrated" in out
    assert "$.values.corner_hz: must be number or string or boolean or null, not array" in out
    assert "$: is missing 'producer'" in out
    assert cli(["validate", "--results", str(target), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False and {item["where"] for item in report["errors"]} >= {"$.checks[1].status"}


def test_validate_results_on_text_that_is_not_json_or_a_missing_file(tmp_path, capsys):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert cli(["validate", "--results", str(broken)]) == 1
    assert "not valid JSON" in capsys.readouterr().out
    assert cli(["validate", "--results", str(tmp_path / "absent.json")]) == 2
    with pytest.raises(SystemExit):
        cli(["validate"])


def test_the_example_passes_the_published_schema_file_and_the_schema_names_its_own_id():
    document = external.schema()
    assert document["$id"] == "sdr-workbench.results/1"
    assert external.check_schema(json.loads(EXAMPLE.read_text(encoding="utf-8"))) == []


def test_the_dm32_project_validates_with_its_run_scope_tests_now_that_they_vote():
    from workbench.project import validate_project

    report = validate_project(DM32)
    assert not [w for w in report.warnings if "run-scope" in w.message]


def test_a_results_name_a_test_cannot_read_is_a_validate_error(tmp_path):
    from workbench.project import validate_project

    project = copy_project(DM32, tmp_path / "proj")

    def rename(manifest):
        manifest["actions"]["rx-chain"]["results"]["name"] = "levels"

    edit_manifest(project, rename)
    report = validate_project(project)
    assert any("also the name of an analyser" in e.message for e in report.errors)
    edit_manifest(project, lambda m: m["actions"]["rx-chain"]["results"].update(name="Rx Chain"))
    assert any("cannot be read by a test" in e.message for e in validate_project(project).errors)


# -- the run verdict ------------------------------------------------------------------------------------------------


def test_keyups_no_test_applied_to_do_not_outrank_the_run_scope_votes():
    from workbench.analysis.tests_eval import _run_verdict
    from workbench.analysis.verdicts import Vote

    silent = {
        "verdict": {"verdict": "unrated", "source": None, "reason": "no tests apply", "sources": [], "refs": []},
        "votes": [],
    }
    computed = _run_verdict({"1": silent, "2": silent}, [Vote("no-misses", "test", verdict="pass", reason="ok")])[
        "computed"
    ]
    assert computed["status"] == "pass" and computed["source"] == "no-misses"
    nothing = _run_verdict({"1": silent}, [])["computed"]
    assert nothing["status"] == "unrated" and nothing["reason"] == "no tests apply"


def test_one_source_with_several_votes_is_named_once_in_the_roll_up():
    from workbench.analysis.verdicts import Vote, roll_up

    votes = [Vote("rx_chain (action, step rxchain)", "analyser", verdict="fail", reason=f"c{i}") for i in range(3)]
    assert roll_up(votes)["sources"] == ["rx_chain (action, step rxchain)"]


def test_a_results_file_cannot_name_the_workbenchs_own_files(tmp_path):
    folder = tmp_path / "run"
    (folder / "analysis").mkdir(parents=True)
    for name in ("run.json", "iq.u8", "rec.json"):
        (folder / name).write_text("{}", encoding="utf-8")
    (folder / "r.json").write_text(
        json.dumps(
            {
                "schema": "sdr-workbench.results/1",
                "producer": {"name": "t"},
                "files": ["run.json", "iq.u8", "rec.json", "./run.json", "analysis"],
            }
        ),
        encoding="utf-8",
    )
    found = external.load_results_file("r.json", folder)
    assert found["files"] == [] and len(found["notes"]) == 5


# -- review fixes ---------------------------------------------------------------------------------------------------


def test_a_huge_integer_is_a_plain_error_not_a_crash_wherever_a_number_goes():
    base = {"schema": "sdr-workbench.results/1", "producer": {"name": "t"}}
    huge = "9" * 400
    for label, body in {
        "values": '{"values": {"a": ' + huge + "}}",
        "keyup time": '{"keyups": [{"t": ' + huge + ', "values": {}}]}',
        "series x": '{"series": [{"name": "s", "x": [' + huge + '], "y": [1]}]}',
        "series dt": '{"series": [{"name": "s", "t0": 0, "dt": ' + huge + ', "y": [1]}]}',
    }.items():
        text = json.dumps(base)[:-1] + ", " + body[1:]
        found, problems = external.check_text(text.encode())
        assert found is None and "too large a number" in problems[0][1], label


def test_one_bad_file_is_one_error_record_and_the_others_are_kept(dm32, monkeypatch):
    write_results(dm32)
    with_steps(dm32, step(dm32))

    def boom(path, run_dir):
        raise OverflowError("int too large to convert to float")

    monkeypatch.setattr(external, "load_results_file", boom)
    summary, _ = analyse(dm32, 1)
    record = ext_record(dm32, 1)
    assert record["status"] == "error" and record["error"] == "The results could not be read: OverflowError"
    assert summary["external"]["rx_chain"]["status"] == "error"  # not "did not run"


def test_validate_results_never_reads_more_than_the_cap_and_refuses_what_is_not_a_plain_file(
    tmp_path, capsys, monkeypatch
):
    big = tmp_path / "big.json"
    with open(big, "wb") as file:
        file.truncate(external.FILE_BYTES + 10)  # sparse, just over the cap
    asked: list[int] = []
    real = external._read

    def spy(path, limit=external.FILE_BYTES + 1):
        asked.append(limit)
        return real(path, limit)

    monkeypatch.setattr(external, "_read", spy)
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(AssertionError("an uncapped read")))
    assert cli(["validate", "--results", str(big)]) == 1
    assert "the limit is 2097152" in capsys.readouterr().out
    assert asked == [external.FILE_BYTES + 1]
    fifo = tmp_path / "pipe.json"
    os.mkfifo(fifo)
    assert cli(["validate", "--results", str(fifo)]) == 2
    assert "not a plain file" in capsys.readouterr().err
    assert cli(["validate", "--results", "/dev/zero"]) == 2


def test_a_pipe_or_a_hard_link_is_not_read_as_a_results_file(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    os.mkfifo(folder / "pipe.json")
    assert "not a plain file" in external.load_results_file("pipe.json", folder).reason  # and it does not block
    outside = tmp_path / "elsewhere.json"
    outside.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    os.link(outside, folder / "linked.json")
    assert "not a plain file" in external.load_results_file("linked.json", folder).reason


def test_a_results_path_at_the_workbenchs_own_files_is_refused(tmp_path):
    folder = tmp_path / "run"
    (folder / "analysis").mkdir(parents=True)
    (folder / "run.json").write_text("{}", encoding="utf-8")
    for path in ("run.json", "analysis/x.json", "rtl.log"):
        assert external.load_results_file(path, folder).reason.startswith("The results path is outside")


def test_a_check_id_with_a_trailing_newline_or_a_repeat_is_refused_and_rtl_log_is_reserved():
    base = {"schema": "sdr-workbench.results/1", "producer": {"name": "t"}}
    found, problems = external.check_text(json.dumps({**base, "checks": [{"id": "a\n", "status": "pass"}]}).encode())
    assert found is None and "does not match" in problems[0][1]
    twice = {**base, "checks": [{"id": "a", "status": "pass"}, {"id": "a", "status": "fail"}]}
    found, problems = external.check_text(json.dumps(twice).encode())
    assert found is None and "same id" in problems[0][1]
    assert "rtl.log" in external.RESERVED


def test_a_run_scope_threshold_reading_tags_is_warned_about(tmp_path):
    from workbench.project import validate_project

    project = copy_project(DM32, tmp_path / "proj")
    edit_manifest(
        project,
        lambda m: m["tests"].append(
            {"id": "t", "kind": "threshold", "applies": {"scope": "run"}, "pass": 'tags.variant == "A3-RF"'}
        ),
    )
    assert any("tags" in w.message and "run-scope" in w.message for w in validate_project(project).warnings)


def test_a_results_path_at_a_workbench_file_is_a_validate_error(tmp_path):
    from workbench.project import validate_project

    project = copy_project(DM32, tmp_path / "proj")
    edit_manifest(project, lambda m: m["actions"]["rx-chain"]["results"].update(path="{run_dir}/run.json"))
    assert any("workbench's own file" in e.message for e in validate_project(project).errors)


def test_a_tool_that_errored_leaves_the_run_unrated_not_a_pass(dm32):
    write_results(dm32, mode="none")
    with_steps(dm32, step(dm32))
    _, tests = analyse(dm32, 1)
    own = [v for v in tests["run"]["votes"] if v["source"] == SOURCE]
    assert sorted((v["kind"], v["status"], v["verdict"]) for v in own) == [
        ("analyser", "error", None),
        ("test", "ok", "unrated"),
    ]
    assert (
        tests["run"]["computed"]["status"] == "unrated"
        and "wrote no results file" in tests["run"]["computed"]["reason"]
    )
    assert tests["run"]["errors"]["analysers"] == 1  # counted once


def test_the_run_verdict_keeps_a_no_vote_keyup_unrated_unless_the_run_has_votes_of_its_own():
    from workbench.analysis.tests_eval import _run_verdict

    passed = {
        "verdict": {"verdict": "pass", "source": "t", "reason": "ok", "sources": ["t"], "refs": []},
        "votes": [{}],
    }
    silent = {
        "verdict": {"verdict": "unrated", "source": None, "reason": "no tests apply", "sources": [], "refs": []},
        "votes": [],
    }
    assert _run_verdict({"1": passed, "2": silent}, [])["computed"]["status"] == "unrated"  # the old rule, unchanged
