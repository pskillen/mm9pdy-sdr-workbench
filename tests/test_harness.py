"""The plug-in harness: isolation, limits, outputs, hostile cases, stale detection and re-runs."""

import json
import os
import time

import numpy as np
import pytest
from plugin_helpers import IQ, detection, make_project, run_direct, with_project

from tests.project_helpers import UV5R, copy_project, edit_manifest
from workbench.analysis import plugins, revs
from workbench.analysis.worker import analyse_run
from workbench.cli import _builtin_options
from workbench.project import read_project
from workbench.sdk import SdkError, smooth_mean, synthetic, verdict


def stored(rev_dir, name, n):
    """The whole stored result of one key-up."""
    return json.loads((rev_dir / "plugins" / name / f"k{n:02d}.json").read_text(encoding="utf-8"))


def light(rev_dir, name):
    return json.loads((rev_dir / "plugins" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def keyup_count():
    return len(detection().keyups)


# --- an OK plug-in round-trips ---------------------------------------------------------------------------------


def test_the_fixture_has_two_keyups(keyup_count):
    assert keyup_count == 2


def test_sdk_named_analog_modes_follow_explicit_gates():
    carrier = synthetic.am_voice(0.7, depth=0)
    automatic, _ = synthetic.make_keyup(carrier, builtins="all")
    named, _ = synthetic.make_keyup(carrier, builtins=("am",))
    assert "am" not in automatic.values
    assert "carrier_dbfs" in named.values["am"]


@pytest.mark.parametrize("settings", [{"enabled": True}, {"enabled": False}, {"mode": "expect"}, {"mode": "off"}])
def test_sdk_all_honors_project_sideband_and_mode(tmp_path, monkeypatch, settings):
    folder = copy_project(UV5R, tmp_path / "project")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            ssb={**settings, "options": {"sideband": "lsb", "audio_bw_hz": 1800}}
        ),
    )
    project, problems = read_project(folder)
    assert project is not None, problems
    monkeypatch.setenv(synthetic.SELFTEST_ENV, json.dumps({"builtin_options": _builtin_options(project)}))
    iq = synthetic.ssb_voice(0.7, sideband="lsb", tones=((1010, 1),), pauses=False)
    automatic, automatic_ctx = synthetic.make_keyup(iq, builtins="all")
    named, ctx = synthetic.make_keyup(iq, builtins=("ssb",))
    assert ("ssb" in automatic.values) is (settings.get("mode") == "expect")
    if settings.get("mode") == "off":
        assert "ssb" not in named.values
        overridden, _ = synthetic.make_keyup(iq, builtins=("ssb",), builtin_options={"ssb": {"sideband": "lsb"}})
        assert "ssb" not in overridden.values
        return
    assert "ssb" in named.values
    for measured, context in ((named, ctx), (automatic, automatic_ctx)):
        if "ssb" in measured.values:
            values = measured.values["ssb"]
            assert values["sideband"] == "lsb" and values["sideband_source"] == "project"
            assert (context.run_dir / "ssb" / values["voice_file"]).is_file()


def test_an_ok_plugin_returns_every_kind_of_output(tmp_path):
    project = make_project(tmp_path / "project", {"ok_all": {"options": {"answer": 42}}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "ok_all", out, {"options": {"answer": 42}})
    assert run["status"] == "ok", run["error"]
    result = run["results"]["1"]
    assert result["status"] == "ok" and result["source"] == "plugin" and result["scope"] == "keyup"
    values = result["values"]
    assert values["n"] == 1 and values["note"] == "short text" and values["flag"] is True and values["none"] is None
    assert values["option"] == 42 and values["ctx_rate"] == 240_000 and values["bandwidth_hz"] == 12_500.0
    assert values["audio_samples"] > 10_000 and values["iq_samples"] > 100_000
    start, stop = values["core_start"], values["core_stop"]
    assert 0 < start < stop <= values["iq_samples"]
    assert result["units"] == {"rms": "counts"}
    level, response = result["series"]
    assert level["name"] == "level" and level["dt"] > 0 and len(level["y"]) == 500
    assert response["x"] == [0, 1, 2] and response["x_unit"] == "kHz" and response["y"] == [0.0, -1.0, None]
    assert result["table"] == {"columns": ["a", "b"], "rows": [[1, "x"], [2, "y"]]}
    assert result["verdict"] == {"status": "pass", "reason": "everything came back", "refs": ["rms"]}
    assert result["notes"] == ["a note"]
    assert result["density"][0]["counts"] == [[1, 2, 3], [4, 5, 6]]
    image = result["images"][0]
    assert image["file"] == "plot.png" and image["path"] == "plugins/ok_all/k01/plot.png"
    assert (out / image["path"]).read_bytes().startswith(b"\x89PNG")
    assert result["sha256"] == plugins.read_block(project, "ok_all").sha256
    assert result["version"] == "1.0.0" and result["rev"] == 1 and result["profiles"] == ["bk4819-2fsk@1"]
    assert not (out / ".scratch").exists(), "the scratch directory is removed"
    assert (out / "logs" / "ok_all.log").exists()


def test_the_worker_stores_a_light_result_and_the_whole_one_beside_it(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    rev_dir = revs.rev_dir(folder, 1)
    summary = json.loads((rev_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["plugins"]["ok_all"]["status"] == "ok" and summary["plugins"]["ok_all"]["version"] == "1.0.0"
    assert summary["errors"] == 0
    short = light(rev_dir, "ok_all")["keyups"]["1"]
    assert short["series"] == [] and short["series_file"] == "plugins/ok_all/k01.json" and "density" not in short
    assert short["values"]["n"] == 1 and short["images"][0]["path"] == "plugins/ok_all/k01/plot.png"
    whole = stored(rev_dir, "ok_all", 1)
    assert len(whole["series"]) == 2 and whole["density"] and whole["table"]
    assert (rev_dir / "plugins" / "ok_all" / "k02" / "plot.png").is_file()
    # the built-ins' values were handed over
    assert whole["values"]["has_levels"] is True
    # the built-in results are all there beside it
    for name in (
        "detector",
        "levels",
        "spectra",
        "audio",
        "fsk2",
        "fsk4",
        "dmr",
        "m17",
        "fm",
        "p25",
        "nxdn",
        "am",
        "ssb",
    ):
        assert (rev_dir / f"{name}.json").is_file()


# --- one key-up failing, crashing, timing out, running out of memory -------------------------------------------


def test_a_plugin_that_raises_on_one_keyup_fails_only_there(tmp_path):
    project = make_project(tmp_path / "project", {"raise_on_2": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "raise_on_2", out)
    assert run["results"]["1"]["status"] == "ok"
    assert run["results"]["2"]["status"] == "error"
    assert "key-up two is bad" in run["results"]["2"]["error"] and "RuntimeError" in run["results"]["2"]["error"]
    assert run["status"] == "error"


def test_a_plugin_that_sleeps_is_stopped_within_its_timeout_and_keeps_what_it_finished(tmp_path):
    project = make_project(tmp_path / "project", {"sleeper": {"timeout_s": 3}})
    out = tmp_path / "rev"
    out.mkdir()
    started = time.monotonic()
    run = run_direct(project, "sleeper", out, {"timeout_s": 3})
    assert time.monotonic() - started < 3 + 4 + 3  # timeout, the kill grace, and a margin for the child's start
    assert run["duration_s"] < 3 + 4 + 3
    assert run["results"]["1"]["status"] == "ok", "key-up 1 finished before the timeout"
    assert run["results"]["2"]["status"] == "timeout" and "longer than 3 s" in run["results"]["2"]["error"]
    assert run["status"] == "timeout"


def test_a_plugin_killed_by_a_signal_gives_error_and_keeps_earlier_keyups(tmp_path):
    project = make_project(tmp_path / "project", {"killed": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "killed", out)
    assert run["results"]["1"]["status"] == "ok"
    assert run["results"]["2"]["status"] == "error" and "SIGKILL" in run["results"]["2"]["error"]


def test_a_plugin_that_allocates_4_gib_gives_a_memory_error_and_nothing_else_stops(tmp_path):
    project = make_project(tmp_path / "project", {"memory_hog": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "memory_hog", out)
    assert run["results"]["1"]["status"] == "ok"
    assert run["results"]["2"]["status"] == "error"
    assert "out of memory" in run["results"]["2"]["error"] and "2048 MiB" in run["results"]["2"]["error"]


def test_the_memory_limit_follows_the_setting(tmp_path):
    project = make_project(tmp_path / "project", {"limits_probe": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "limits_probe", out, limits=plugins.Limits(memory_bytes=3 * 2**30))
    assert run["results"]["1"]["values"]["RLIMIT_AS"] == 3 * 2**30


def test_a_plugin_that_calls_sys_exit_is_that_keyups_error(tmp_path):
    project = make_project(tmp_path / "project", {"quiet_exit": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "quiet_exit", out)
    assert all(item["status"] == "error" and "sys.exit" in item["error"] for item in run["results"].values())


def test_a_hung_plugin_cannot_outlive_its_cpu_limit_setting(tmp_path):
    project = make_project(tmp_path / "project", {"limits_probe": {"timeout_s": 7}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "limits_probe", out, {"timeout_s": 7})
    values = run["results"]["1"]["values"]
    assert values["pdeathsig"] == 9, "if the worker dies the plug-in is killed with it"
    assert values["soft_as"] == values["RLIMIT_AS"], "soft and hard limits match, so it cannot raise them"
    assert values["RLIMIT_CPU"] == 7 + 5 and values["RLIMIT_NOFILE"] == 256 and values["RLIMIT_FSIZE"] == 64 * 2**20


def test_a_cpu_hog_is_stopped_by_the_wall_clock(tmp_path):
    project = make_project(tmp_path / "project", {"cpu_burner": {"timeout_s": 2}})
    out = tmp_path / "rev"
    out.mkdir()
    started = time.monotonic()
    run = run_direct(project, "cpu_burner", out, {"timeout_s": 2})
    assert time.monotonic() - started < 2 + 4 + 3
    assert run["results"]["1"]["status"] == "timeout"


def test_killing_the_plugin_never_takes_the_worker_down_or_hides_other_results(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"killed": {}, "ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    rev_dir = revs.rev_dir(folder, 1)
    summary = json.loads((rev_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["plugins"]["killed"]["status"] == "error" and summary["plugins"]["ok_all"]["status"] == "ok"
    assert summary["errors"] == 1
    levels = json.loads((rev_dir / "levels.json").read_text(encoding="utf-8"))["keyups"]
    assert all(item["status"] == "ok" for item in levels.values())


# --- bad output --------------------------------------------------------------------------------------------------


def test_a_30000_point_series_is_an_error_with_the_reason(tmp_path):
    project = make_project(tmp_path / "project", {"too_many_points": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "too_many_points", out)
    error = run["results"]["1"]["error"]
    assert run["results"]["1"]["status"] == "error" and "30000 points" in error and "20000" in error


def test_a_dict_as_a_value_is_an_error_with_the_reason(tmp_path):
    project = make_project(tmp_path / "project", {"dict_value": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "dict_value", out)
    assert run["results"]["1"]["status"] == "error" and "values.nested" in run["results"]["1"]["error"]


def test_an_import_of_a_missing_module_says_which(tmp_path):
    project = make_project(tmp_path / "project", {"missing_module": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "missing_module", out)
    assert run["status"] == "error"
    assert all("missing module not_a_module_xyz" in item["error"] for item in run["results"].values())


def test_a_file_without_a_version_or_with_a_bad_scope_is_refused(tmp_path):
    project = make_project(tmp_path / "project", {"no_version": {}, "wrong_scope": {}})
    out = tmp_path / "rev"
    out.mkdir()
    assert "VERSION" in run_direct(project, "no_version", out)["results"]["1"]["error"]
    assert "SCOPE" in run_direct(project, "wrong_scope", out)["results"]["1"]["error"]


def test_a_result_the_child_forged_after_the_harness_is_checked_again(tmp_path):
    project = make_project(tmp_path / "project", {"forge_out": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "forge_out", out)
    assert all(item["status"] == "error" and "30000 points" in item["error"] for item in run["results"].values())


@pytest.mark.parametrize("side, ok", [(256, True), (257, False)])
def test_a_density_is_held_to_256_by_256(tmp_path, side, ok):
    project = make_project(tmp_path / "project", {"density_big": {"options": {"side": side}}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "density_big", out, {"options": {"side": side}})
    result = run["results"]["1"]
    assert (result["status"] == "ok") is ok
    if not ok:
        assert "at most 256 by 256" in result["error"]
    else:
        assert len(result["density"][0]["counts"]) == 256


# --- hostile images -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mode, words",
    [
        ("symlink", "Symbolic links are not allowed"),
        ("traversal", "plain file name"),
        ("absolute", "plain file name"),
        ("fake_png", "not a PNG"),
        ("script_svg", "script"),
        ("huge", "limit is"),
        ("missing", "was not written"),
        ("nine", "at most 8"),
    ],
)
def test_hostile_images_are_refused(tmp_path, mode, words):
    options = {"options": {"mode": mode}}
    project = make_project(tmp_path / "project", {"image_escape": options})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "image_escape", out, options)
    result = run["results"]["1"]
    assert result["status"] == "error" and words in result["error"], result["error"]
    assert not list(out.rglob("passwd")), "nothing outside the scratch directory was copied in"
    assert not (out / "plugins" / "image_escape" / "k01").exists() or not any(
        (out / "plugins" / "image_escape" / "k01").iterdir()
    )


# --- environment and where it runs ----------------------------------------------------------------------------------


def test_the_environment_is_scrubbed_and_the_scratch_directory_is_the_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_SRC", "do-not-leak")
    monkeypatch.setenv("ACTION_TOKEN", "do-not-leak")
    project = make_project(tmp_path / "project", {"env_probe": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "env_probe", out)
    values = run["results"]["1"]["values"]
    assert values["lab_src"] == "absent"
    names = set(values["names"].split(","))
    assert {"PATH", "HOME", "LANG", "PYTHONHASHSEED", "OMP_NUM_THREADS"} <= names
    assert "ACTION_TOKEN" not in names and "LAB_SRC" not in names
    assert names <= {"PATH", "HOME", "LANG", "PYTHONHASHSEED", "OMP_NUM_THREADS", "LC_CTYPE", "PWD"}
    assert str(out / ".scratch" / "env_probe") == os.path.realpath(values["cwd"]) == os.path.realpath(values["home"])


def test_the_plugin_runs_from_a_copy_so_editing_the_file_mid_run_changes_nothing(tmp_path):
    project = make_project(tmp_path / "project", {"raise_on_2": {}})
    block = plugins.read_block(project, "raise_on_2", {})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "raise_on_2", out)
    assert run["results"]["1"]["sha256"] == block.sha256


# --- capture scope --------------------------------------------------------------------------------------------------


def test_a_capture_scope_plugin_streams_the_capture_file(tmp_path):
    project = make_project(tmp_path / "project", {"capture_scope": {}})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "capture_scope", out)
    result = run["results"]["capture"]
    assert result["status"] == "ok" and result["scope"] == "capture", result.get("error")
    assert result["values"]["samples"] == result["values"]["file_samples"] == os.path.getsize(IQ) // 2
    assert result["values"]["keyups"] == 2 and result["values"]["first_slice"] == 1000


def test_a_capture_scope_result_is_stored_under_capture(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"capture_scope": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    rev_dir = revs.rev_dir(folder, 1)
    assert light(rev_dir, "capture_scope")["capture"]["values"]["keyups"] == 2
    assert (rev_dir / "plugins" / "capture_scope" / "capture.json").is_file()


# --- project files as reference inputs (a lab table) ------------------------------------------------------------------


def test_a_reference_file_reaches_the_plugin_through_ctx_reference(tmp_path):
    settings = {"references": {"table": "data/table.json"}}
    project = make_project(tmp_path / "project", {"reference_reader": settings})
    (project / "data").mkdir()
    (project / "data" / "table.json").write_text(json.dumps({"rows": [1, 2, 3]}), encoding="utf-8")
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "reference_reader", out, settings)
    result = run["results"]["capture"]
    assert result["status"] == "ok", result.get("error")
    assert result["values"] == {"rows": 3, "path_name": "table.json"}
    assert result["references"] == {
        "table": plugins.read_block(project, "reference_reader", settings).reference_sha256["table"]
    }


@pytest.mark.parametrize(
    "relative",
    ["../outside.json", "/etc/passwd", "data/../../outside.json", "data/link.json", "data", "nothing.json", ""],
)
def test_a_reference_outside_the_project_or_not_a_plain_file_is_refused(tmp_path, relative):
    project = make_project(tmp_path / "project", {"reference_reader": {}})
    (project / "data").mkdir()
    (tmp_path / "outside.json").write_text("{}", encoding="utf-8")
    (project / "data" / "link.json").symlink_to(tmp_path / "outside.json")
    with pytest.raises(plugins.PluginError):
        plugins.resolve_reference(project, relative)


def test_a_bad_reference_is_that_analysers_error_and_nothing_runs(tmp_path):
    settings = {"references": {"table": "../outside.json"}}
    project = make_project(tmp_path / "project", {"reference_reader": settings})
    out = tmp_path / "rev"
    out.mkdir()
    run = run_direct(project, "reference_reader", out, settings)
    assert run["status"] == "error" and "reference table" in run["results"]["capture"]["error"]
    assert not (out / "logs" / "reference_reader.log").exists(), "the plug-in never started"


# --- stale -----------------------------------------------------------------------------------------------------------


def _result(project, name="raise_on_2", settings=None):
    block = plugins.read_block(project, name, settings or {})
    return {"source": "plugin", **block.fingerprint()}, block


def test_a_result_is_stale_when_the_version_changes(tmp_path):
    project = make_project(tmp_path / "project", {"raise_on_2": {}})
    result, _ = _result(project)
    assert plugins.stale(result, plugins.read_block(project, "raise_on_2", {}).fingerprint()) is None
    path = project / "analysers" / "raise_on_2.py"
    path.write_text(path.read_text().replace('"1.0.0"', '"1.1.0"'), encoding="utf-8")
    reason = plugins.stale(result, plugins.read_block(project, "raise_on_2", {}).fingerprint())
    assert reason.startswith("VERSION changed from 1.0.0 to 1.1.0")


def test_a_result_is_stale_when_only_the_file_changes_and_says_the_version_was_not_bumped(tmp_path):
    project = make_project(tmp_path / "project", {"raise_on_2": {}})
    result, _ = _result(project)
    path = project / "analysers" / "raise_on_2.py"
    path.write_text(path.read_text() + "\n# a comment\n", encoding="utf-8")
    reason = plugins.stale(result, plugins.read_block(project, "raise_on_2", {}).fingerprint())
    assert reason.startswith("file changed but VERSION was not bumped")


def test_a_result_is_stale_when_its_reference_file_changes(tmp_path):
    settings = {"references": {"table": "data/table.json"}}
    project = make_project(tmp_path / "project", {"reference_reader": settings})
    (project / "data").mkdir()
    (project / "data" / "table.json").write_text("{}", encoding="utf-8")
    result, _ = _result(project, "reference_reader", settings)
    (project / "data" / "table.json").write_text('{"rows": []}', encoding="utf-8")
    reason = plugins.stale(result, plugins.read_block(project, "reference_reader", settings).fingerprint())
    assert reason.startswith("reference file table changed")


def test_with_stale_marks_an_ok_result_stale_but_leaves_a_failure_alone():
    current = {"version": "2", "sha256": "x", "references": {}}
    ok = {"source": "plugin", "status": "ok", "version": "1", "sha256": "x", "references": {}}
    failed = {**ok, "status": "error"}
    assert plugins.with_stale(ok, current)["status"] == "stale" and "stale" in plugins.with_stale(ok, current)
    assert plugins.with_stale(failed, current)["status"] == "error"
    assert plugins.with_stale(ok, None) is ok
    assert plugins.with_stale({"source": "builtin", "status": "ok"}, current)["status"] == "ok"


# --- --only keeps the rest -------------------------------------------------------------------------------------------


def test_only_reruns_one_plugin_and_carries_the_others_and_the_builtins_forward(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}, "raise_on_2": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    first = revs.rev_dir(folder, 1)
    before = stored(first, "ok_all", 1)
    path = project / "analysers" / "raise_on_2.py"
    path.write_text(path.read_text().replace("n == 2", "n == 99").replace('"1.0.0"', '"1.0.1"'), encoding="utf-8")
    analyse_run(folder, 2, only="raise_on_2")
    second = revs.rev_dir(folder, 2)
    assert light(second, "raise_on_2")["keyups"]["2"]["status"] == "ok", "the changed plug-in ran again"
    assert light(second, "raise_on_2")["keyups"]["2"]["version"] == "1.0.1"
    assert stored(second, "ok_all", 1) == before, "the other plug-in's result is carried over untouched"
    assert (second / "plugins" / "ok_all" / "k01" / "plot.png").is_file() and (second / "logs" / "ok_all.log").is_file()
    summary = json.loads((second / "summary.json").read_text(encoding="utf-8"))
    assert summary["plugins"]["ok_all"]["status"] == "ok" and summary["plugins"]["raise_on_2"]["status"] == "ok"
    assert (second / "levels.json").read_text() == (first / "levels.json").read_text()


def test_only_a_builtin_keeps_every_plugin_result(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    before = stored(revs.rev_dir(folder, 1), "ok_all", 2)
    analyse_run(folder, 2, only="levels")
    assert stored(revs.rev_dir(folder, 2), "ok_all", 2) == before


def test_only_an_unknown_name_is_refused_before_anything_is_written(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    with pytest.raises(ValueError, match="no analyser called 'nope'"):
        analyse_run(folder, 1, only="nope")
    assert not (folder / "analysis").exists()


def test_a_disabled_plugin_does_not_run(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {"enabled": False}, "raise_on_2": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    summary = json.loads((revs.rev_dir(folder, 1) / "summary.json").read_text(encoding="utf-8"))
    assert set(summary["plugins"]) == {"raise_on_2"}


def test_a_run_without_a_project_folder_just_has_no_plugins(analyse, make_run):
    summary, _levels, _detector = analyse(make_run(IQ))
    assert summary["plugins"] == {}


# --- the SDK's own helpers -------------------------------------------------------------------------------------------


def test_smooth_mean_accumulates_in_float64():
    x = np.full(20_000_000, 0.1, np.float32)
    out = smooth_mean(x, 1001)
    assert out.dtype == np.float64
    assert np.allclose(out[10_000:-10_000], 0.1, atol=1e-6)
    naive = np.cumsum(x)  # float32 running sum: what the SDK refuses to do
    assert abs((naive[-1] - naive[-1001]) / 1000 - 0.1) > 1e-4


def test_smooth_mean_edges_use_only_the_samples_that_exist():
    out = smooth_mean([1.0, 2.0, 3.0, 4.0, 5.0], 3)
    assert out.tolist() == [1.5, 2.0, 3.0, 4.0, 4.5]
    assert smooth_mean([1, 2, 3], 1).tolist() == [1, 2, 3]
    with pytest.raises(SdkError):
        smooth_mean([1, 2], 0)


def test_verdict_checks_its_status():
    assert verdict("warn", "close") == {"status": "warn", "reason": "close"}
    with pytest.raises(SdkError):
        verdict("great", "x")
