"""Review fixes: hostile output that must not sink the analysis, bounded errors, escaped children, and small items."""

import json
import os
import sys
import time

import pytest
from plugin_helpers import IQ, make_project, run_direct, with_project

from workbench.analysis import plugins, revs
from workbench.analysis.worker import analyse_run
from workbench.sdk.selftest import main as selftest_main


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return "Z" not in open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False


def direct(tmp_path, name, settings=None):
    project = make_project(tmp_path / "project", {name: settings or {}})
    out = tmp_path / "rev"
    out.mkdir()
    return run_direct(project, name, out, settings or {}), out


@pytest.mark.parametrize("name", ["deep_forge", "big_int_forge"])
def test_forged_output_that_is_deep_or_huge_is_that_analysers_error(tmp_path, name):
    run, _ = direct(tmp_path, name)  # must not raise
    assert run["status"] == "error"
    assert all(item["status"] == "error" for item in run["results"].values())


def test_a_forged_plugin_cannot_sink_the_builtins(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"deep_forge": {}, "big_int_forge": {}, "ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    rev_dir = revs.rev_dir(folder, 1)
    summary = json.loads((rev_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["plugins"]["ok_all"]["status"] == "ok"
    assert (
        summary["plugins"]["deep_forge"]["status"] == "error"
        and summary["plugins"]["big_int_forge"]["status"] == "error"
    )
    assert (rev_dir / "levels.json").is_file() and (rev_dir / "fsk2.json").is_file()


def test_the_worker_survives_run_plugin_itself_raising(tmp_path, make_run, monkeypatch):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)

    def boom(*args, **kwargs):
        raise RecursionError("deep")

    monkeypatch.setattr(plugins, "run_plugin", boom)
    analyse_run(folder, 1)
    summary = json.loads((revs.rev_dir(folder, 1) / "summary.json").read_text(encoding="utf-8"))
    assert summary["plugins"]["ok_all"]["status"] == "error" and summary["errors"] >= 1
    assert (revs.rev_dir(folder, 1) / "levels.json").is_file()


@pytest.mark.parametrize("name", ["huge_error", "huge_fatal"])
def test_error_text_is_bounded(tmp_path, name):
    run, _ = direct(tmp_path, name)
    for result in run["results"].values():
        assert result["status"] == "error"
        assert len(result["error"]) <= plugins.ERROR_MAX_CHARS + 3
        assert len(json.dumps(result)) < 20_000


def test_a_child_that_leaves_its_process_group_is_killed_when_the_analyser_ends(tmp_path):
    run, _ = direct(tmp_path, "escaper")
    pid = run["results"]["1"]["values"]["pid"]
    deadline = time.monotonic() + 3
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(pid)


def test_a_child_that_left_its_group_is_killed_at_the_timeout(tmp_path):
    pidfile = tmp_path / "pid"
    settings = {"timeout_s": 2, "options": {"pidfile": str(pidfile)}}
    run, _ = direct(tmp_path, "escaper_hang", settings)
    assert run["status"] == "timeout"
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 3
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not alive(pid)


def test_a_child_the_caller_already_had_survives_a_plugin_run(tmp_path):
    import subprocess

    bystander = subprocess.Popen(["sleep", "300"])  # like a server or browser a fixture started
    other = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        run, _ = direct(tmp_path, "escaper")
        pid = run["results"]["1"]["values"]["pid"]
        deadline = time.monotonic() + 3
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not alive(pid), "what the plug-in started is still killed"
        assert bystander.poll() is None and other.poll() is None, "the caller's own children are untouched"
    finally:
        for child in (bystander, other):
            child.kill()
            child.wait()


def test_writing_too_much_to_the_output_folder_is_an_error(tmp_path):
    run, out = direct(tmp_path, "writes_much")
    assert all("wrote too much" in item["error"] for item in run["results"].values())
    assert not (out / ".scratch").exists()


def test_a_sigkill_is_not_called_cpu_time_unless_it_was():
    limits = plugins.Limits()
    assert "out-of-memory" in plugins._describe_exit(-9, "", limits, 60, elapsed_s=3.0)
    assert "CPU time" in plugins._describe_exit(-9, "", limits, 5, elapsed_s=10.0)
    assert "CPU time" in plugins._describe_exit(-24, "", limits, 60, elapsed_s=1.0)


@pytest.mark.parametrize("mode", ["prefixed", "entity"])
def test_svg_script_tricks_are_refused(tmp_path, mode):
    run, _ = direct(tmp_path, "svg_tricks", {"options": {"mode": mode}})
    assert run["results"]["1"]["status"] == "error"


def test_reference_hashes_are_remembered_until_the_file_changes(tmp_path):
    path = tmp_path / "table.json"
    path.write_text("one")
    first = plugins._sha256(path)
    assert plugins._sha256(path) == first and len(plugins._HASHES) >= 1
    path.write_text("two!")
    assert plugins._sha256(path) != first


def test_an_analyser_named_like_a_stdlib_module_can_be_self_tested(tmp_path):
    project = make_project(tmp_path / "project", {"random": {}})
    (project / "analysers" / "random_test.py").write_text(
        "import unittest\n\nimport random\n\n\nclass T(unittest.TestCase):\n"
        "    def test_it(self):\n        self.assertEqual(random.VERSION, '1.0.0')\n",
        encoding="utf-8",
    )
    assert selftest_main([str(project / "analysers" / "random_test.py")]) == 0


def test_a_self_test_puts_sys_path_and_modules_back(tmp_path):
    import random as stdlib_random

    project = make_project(tmp_path / "project", {"random": {}})
    (project / "analysers" / "random_test.py").write_text(
        "import unittest\n\nimport random\n\n\nclass T(unittest.TestCase):\n"
        "    def test_it(self):\n        self.assertEqual(random.VERSION, '1.0.0')\n",
        encoding="utf-8",
    )
    before = list(sys.path)
    assert selftest_main([str(project / "analysers" / "random_test.py")]) == 0
    assert sys.modules["random"] is stdlib_random
    assert not hasattr(sys.modules["random"], "VERSION")
    assert sys.path == before
    assert "random_test" not in sys.modules


def test_a_provisional_analysis_does_not_run_plugins_but_carries_the_last_ones(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    before = json.loads((revs.rev_dir(folder, 1) / "plugins" / "ok_all" / "k01.json").read_text(encoding="utf-8"))
    analyse_run(folder, 2, upto_bytes=os.path.getsize(IQ))
    second = revs.rev_dir(folder, 2)
    assert json.loads((second / "plugins" / "ok_all" / "k01.json").read_text(encoding="utf-8")) == before
