"""`sdr-workbench selftest`: each analyser's own test on synthetic IQ, recorded per analyser."""

import json

from plugin_helpers import make_project
from project_helpers import UV5R, copy_project
from test_runs_api import authorize, make_client

from workbench.analysis import plugins
from workbench.cli import main


def run(tmp_path, *args):
    return main(["--config", str(tmp_path / "config" / "config.json"), "--data", str(tmp_path / "data"), *args])


def record(tmp_path, project_id="uv5r-mini-messaging"):
    return json.loads((tmp_path / "data" / "selftest" / f"{project_id}.json").read_text(encoding="utf-8"))


def write_test(folder, name, body):
    (folder / "analysers" / f"{name}_test.py").write_text(body, encoding="utf-8")


def test_the_example_project_passes_and_the_result_is_recorded(tmp_path, capsys):
    assert run(tmp_path, "selftest", str(UV5R)) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "PASS    fsk_frame_timing 1.0.0"
    assert out.strip().endswith("uv5r-mini-messaging: 1 of 1 analyser(s) passed their self-test")
    entry = record(tmp_path)["fsk_frame_timing"]
    assert entry["status"] == "pass" and entry["version"] == "1.0.0" and len(entry["sha256"]) == 64
    assert entry["ran_at"] and "OK" in entry["output_tail"]


def test_json_output_has_every_analyser(tmp_path, capsys):
    assert run(tmp_path, "selftest", str(UV5R), "--json") == 0
    body = json.loads(capsys.readouterr().out)
    assert body["ok"] is True and body["project"] == "uv5r-mini-messaging"
    assert body["analysers"]["fsk_frame_timing"]["status"] == "pass"


def test_a_failing_test_exits_one_and_shows_why(tmp_path, capsys):
    folder = copy_project(UV5R, tmp_path / "project")
    write_test(
        folder,
        "fsk_frame_timing",
        "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(1, 2)\n",
    )
    assert run(tmp_path, "selftest", str(folder)) == 1
    out = capsys.readouterr().out
    assert out.startswith("FAIL    fsk_frame_timing") and "AssertionError: 1 != 2" in out
    assert record(tmp_path)["fsk_frame_timing"]["status"] == "fail"


def test_a_test_that_cannot_import_its_analyser_fails_with_the_reason(tmp_path, capsys):
    folder = copy_project(UV5R, tmp_path / "project")
    write_test(folder, "fsk_frame_timing", "import not_a_module_xyz\n")
    assert run(tmp_path, "selftest", str(folder)) == 1
    assert "not_a_module_xyz" in capsys.readouterr().out


def test_an_analyser_with_no_test_is_reported_not_failed(tmp_path, capsys):
    folder = copy_project(UV5R, tmp_path / "project")
    (folder / "analysers" / "fsk_frame_timing_test.py").unlink()
    assert run(tmp_path, "selftest", str(folder)) == 0
    assert capsys.readouterr().out.startswith("NO TEST ")
    assert record(tmp_path)["fsk_frame_timing"]["status"] == "none"


def test_a_file_with_no_tests_in_it_fails(tmp_path, capsys):
    folder = copy_project(UV5R, tmp_path / "project")
    write_test(folder, "fsk_frame_timing", "import unittest\n")
    assert run(tmp_path, "selftest", str(folder)) == 1
    assert "holds no unittest tests" in capsys.readouterr().out


def test_the_test_runs_with_a_scrubbed_environment(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LAB_SRC", "do-not-leak")
    folder = copy_project(UV5R, tmp_path / "project")
    write_test(
        folder,
        "fsk_frame_timing",
        "import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n"
        "    def test_env(self):\n        self.assertNotIn('LAB_SRC', os.environ)\n        self.assertEqual(os.environ['OMP_NUM_THREADS'], '1')\n",
    )
    assert run(tmp_path, "selftest", str(folder)) == 0


def test_a_test_that_hangs_is_stopped(tmp_path):
    folder = copy_project(UV5R, tmp_path / "project")
    write_test(
        folder,
        "fsk_frame_timing",
        "import time\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        time.sleep(999)\n",
    )
    result = plugins.run_selftest(folder, "fsk_frame_timing", timeout_s=2)
    assert result["status"] == "timeout" and "longer than 2 s" in result["output_tail"]


def test_running_a_selftest_leaves_no_files_in_the_project(tmp_path):
    folder = copy_project(UV5R, tmp_path / "project")
    before = sorted(path.relative_to(folder) for path in folder.rglob("*"))
    assert run(tmp_path, "selftest", str(folder)) == 0
    assert sorted(path.relative_to(folder) for path in folder.rglob("*")) == before


def test_a_project_with_no_custom_analysers_says_so(tmp_path, capsys):
    folder = make_project(tmp_path / "project", {})
    assert run(tmp_path, "selftest", str(folder)) == 0
    assert "no custom analysers" in capsys.readouterr().out
    assert not (tmp_path / "data" / "selftest").exists()


def test_an_unknown_project_or_a_broken_one_is_exit_two(tmp_path, capsys):
    assert run(tmp_path, "selftest", "no-such-project") == 2
    assert "No project folder or registered project" in capsys.readouterr().err
    broken = tmp_path / "broken"
    broken.mkdir()
    assert run(tmp_path, "selftest", str(broken)) == 2


def test_the_project_detail_carries_the_last_result_and_notices_when_it_is_outdated(tmp_path):
    folder = copy_project(UV5R, tmp_path / "project")
    assert run(tmp_path, "selftest", str(folder)) == 0
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        [analyser] = client.get("/api/projects/uv5r-mini-messaging").json()["analysers"]
        assert analyser["selftest"]["status"] == "pass" and analyser["selftest"]["outdated"] is False
        path = folder / "analysers" / "fsk_frame_timing.py"
        path.write_text(path.read_text() + "\n# edited\n", encoding="utf-8")
        [analyser] = client.get("/api/projects/uv5r-mini-messaging").json()["analysers"]
        assert analyser["selftest"]["status"] == "pass" and analyser["selftest"]["outdated"] is True


def test_the_project_detail_says_null_before_any_run(tmp_path):
    with make_client(tmp_path, projects=[UV5R]) as client:
        authorize(client)
        [analyser] = client.get("/api/projects/uv5r-mini-messaging").json()["analysers"]
        assert analyser["selftest"] is None
