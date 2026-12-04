"""Parsing and state tests for ci_watch.py, and check.sh's tmp/gate/ output. No server, no real gate.

python3 -I tools/ci_watch/test_ci_watch.py      (also collected by pytest)
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ci_watch", HERE / "ci_watch.py")
cw = importlib.util.module_from_spec(spec)
sys.modules["ci_watch"] = cw
spec.loader.exec_module(cw)

RUNNING_LOG = "..........F.....s........                                                  [ 12%]\n" + (
    "." * 40 + "                         [ 33%]\n"
)
FINISHED_LOG = """\
.....F..                                                                 [100%]
=================================== FAILURES ===================================
_______________________________ test_waterfall _________________________________

    def test_waterfall():
>       assert rows == 3
E       assert 2 == 3

tests/test_view.py:10: AssertionError
=========================== short test summary info ============================
FAILED tests/test_view.py::test_waterfall - assert 2 == 3
FAILED tests/test_view.py::test_other
1 failed, 6 passed, 2 skipped in 4.21s
"""


class Parse(unittest.TestCase):
    def test_progress_counts_marks_and_percent(self):
        r = cw.parse_pytest(RUNNING_LOG)
        self.assertEqual(r["counts"], {"passed": 63, "failed": 1, "skipped": 1, "errors": 0})
        self.assertEqual(r["pct"], 33)
        self.assertFalse(r["done"])

    def test_finished_log_uses_the_summary_and_finds_the_assertion(self):
        r = cw.parse_pytest(FINISHED_LOG)
        self.assertTrue(r["done"])
        self.assertEqual(r["counts"], {"passed": 6, "failed": 1, "skipped": 2, "errors": 0})
        self.assertEqual(r["pct"], 100)
        self.assertEqual(r["failures"][0], {"test": "tests/test_view.py::test_waterfall", "why": "assert 2 == 3"})
        self.assertEqual(r["failures"][1]["test"], "tests/test_view.py::test_other")

    def test_colour_codes_and_file_prefixes_are_ignored(self):
        r = cw.parse_pytest("tests/test_a.py \x1b[32m..\x1b[0m\x1b[31mF\x1b[0m   [ 50%]\n")
        self.assertEqual((r["counts"]["passed"], r["counts"]["failed"], r["pct"]), (2, 1, 50))

    def test_empty_log(self):
        self.assertEqual(cw.parse_pytest("")["counts"]["passed"], 0)


class Procs(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(cw.proc_kind(["bash", "scripts/check.sh", "--e2e"]), "check.sh")
        self.assertEqual(cw.proc_kind(["/x/.venv/bin/python", ".venv/bin/pytest", "-q"]), "pytest")
        self.assertEqual(cw.proc_kind(["python3", "-m", "pytest", "-q"]), "pytest")
        self.assertIsNone(cw.proc_kind(["vim", "scripts/check.sh"]))
        self.assertIsNone(cw.proc_kind(["python3", "-c", "import execnet"]))

    def test_markers(self):
        self.assertEqual(
            cw.markers_of(["python", "pytest", "-q", "-m", "not e2e and not hardware"]), "not e2e and not hardware"
        )
        self.assertIsNone(cw.markers_of(["python", "pytest", "-q"]))

    def test_proc_table_sees_a_fake_check_sh(self):
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "check.sh"
            script.write_text("#!/bin/bash\nsleep 30\n")
            p = subprocess.Popen(["bash", str(script), "--e2e"], cwd=d)
            try:
                found = cw.proc_table()
                mine = [x for x in found.values() if x["pid"] == p.pid]
                self.assertEqual(mine[0]["kind"], "check.sh")
                self.assertEqual(os.path.realpath(mine[0]["cwd"]), os.path.realpath(d))
            finally:
                p.kill()
                p.wait()


def write_run(path, **kw):
    gdir = Path(path) / "tmp" / "gate"
    gdir.mkdir(parents=True, exist_ok=True)
    run = {
        "version": 1,
        "started": 1000,
        "branch": "b",
        "head": "abcdef0123",
        "pid": 4242,
        "args": "",
        "finished": None,
        "exit": None,
        "steps": [],
    }
    run.update(kw)
    (gdir / "run.json").write_text(json.dumps(run))
    return gdir


class State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_never_run(self):
        self.assertEqual(cw.gate_state(self.tmp, 2000, [])["state"], "never")

    def test_running_with_progress_and_eta_from_last_run(self):
        gdir = write_run(
            self.tmp,
            steps=[
                {"name": "ruff-check", "state": "passed", "started": 1000, "seconds": 2, "exit": 0},
                {"name": "ruff-format", "state": "passed", "started": 1002, "seconds": 1, "exit": 0},
                {"name": "unit", "state": "running", "started": 1003},
            ],
        )
        (gdir / "unit.log").write_text(RUNNING_LOG)
        (gdir / "last.json").write_text(
            json.dumps({"finished": 900, "exit": 0, "steps": [{"name": "unit", "state": "passed", "seconds": 600}]})
        )
        g = cw.gate_state(self.tmp, 1103, [], alive=lambda pid: True)
        self.assertEqual(g["state"], "running")
        self.assertEqual(g["current"], "unit")
        self.assertEqual(g["counts"]["failed"], 1)
        # 33 % after 100 s: about 200 s to go by the log's own pace
        self.assertAlmostEqual(g["eta_s"], 203, delta=5)

    def test_dead_script_is_stopped_not_running(self):
        write_run(self.tmp, steps=[{"name": "unit", "state": "running", "started": 1000}])
        self.assertEqual(cw.gate_state(self.tmp, 1100, [], alive=lambda pid: False)["state"], "stopped")

    def test_failed_run_reports_failures(self):
        gdir = write_run(
            self.tmp,
            finished=1010,
            exit=1,
            steps=[{"name": "unit", "state": "failed", "started": 1000, "seconds": 10, "exit": 1}],
        )
        (gdir / "unit.log").write_text(FINISHED_LOG)
        g = cw.gate_state(self.tmp, 5000, [])
        self.assertEqual((g["state"], g["elapsed"]), ("failed", 10))
        self.assertEqual(g["failures"][0]["why"], "assert 2 == 3")

    def test_e2e_flag_adds_a_pending_step(self):
        write_run(self.tmp, args="--e2e", steps=[{"name": "ruff-check", "state": "running", "started": 1000}])
        g = cw.gate_state(self.tmp, 1001, [], alive=lambda pid: True)
        self.assertEqual([s["name"] for s in g["steps"]], ["ruff-check", "ruff-format", "collect", "unit", "e2e"])
        self.assertTrue(g["eta_partial"])

    def test_long_step_with_no_estimate_is_unknown_not_100(self):
        """e2e running, before pytest's first [ NN%] marker, with no previous e2e time anywhere."""
        steps = [
            {"name": "ruff-check", "state": "passed", "started": 1000, "seconds": 0, "exit": 0},
            {"name": "ruff-format", "state": "passed", "started": 1000, "seconds": 0, "exit": 0},
            {"name": "unit", "state": "passed", "started": 1000, "seconds": 960, "exit": 0},
            {"name": "e2e", "state": "running", "started": 1960},
        ]
        gdir = write_run(self.tmp, args="--e2e", steps=steps)
        (gdir / "e2e.log").write_text("." * 46)
        g = cw.gate_state(self.tmp, 3400, [], alive=lambda pid: True)
        self.assertEqual(g["state"], "running")
        self.assertIsNone(g["pct"])
        self.assertIsNone(g["eta_s"])
        self.assertEqual(g["eta_unknown"], ["e2e"])
        row = {"name": "wt", "branch": "b", "head": "abcdef0", "subject": "s", "pr": None, "gate": g, "procs": []}
        text = cw.render_text(
            {"now": 3400, "errors": [], "headroom": cw.headroom(), "checkouts": [row], "recent": [], "jobq": []}
        )
        self.assertIn("RUNNING ?% e2e", text)
        self.assertIn("ETA unknown (no previous time for e2e)", text)

    def test_remembered_time_is_not_replaced_by_an_older_run(self):
        seen = {}
        newer = {"finished": 2000, "steps": [{"name": "unit", "state": "passed", "seconds": 900}]}
        older = {"finished": 1000, "steps": [{"name": "unit", "state": "passed", "seconds": 300}]}
        cw.remember_refs(seen, [newer, older])
        self.assertEqual(seen["unit"], (2000, 900))
        cw.remember_refs(seen, [older])  # the newer run's worktree was removed
        self.assertEqual(seen["unit"], (2000, 900))
        cw.remember_refs(seen, [{"finished": 3000, "steps": [{"name": "unit", "state": "passed", "seconds": 950}]}])
        self.assertEqual(seen["unit"], (3000, 950))

    def test_a_step_that_passed_in_a_failed_run_still_gives_its_time(self):
        failed_later = {
            "finished": 900,
            "exit": 1,
            "steps": [
                {"name": "unit", "state": "passed", "seconds": 600},
                {"name": "e2e", "state": "failed", "seconds": 30},
            ],
        }
        self.assertEqual(cw.step_refs(None, [failed_later]), {"unit": 600})


E2E_STEPS = [
    {"name": "ruff-check", "state": "passed", "started": 1000, "seconds": 2, "exit": 0},
    {"name": "ruff-format", "state": "passed", "started": 1002, "seconds": 1, "exit": 0},
    {"name": "unit", "state": "passed", "started": 1003, "seconds": 900, "exit": 0},
    {"name": "e2e", "state": "running", "started": 1903},
]


class Stored(unittest.TestCase):
    """Step times kept in the monitor's own state file, and the jobq whole-run fallback."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.state = self.tmp / "state" / "step-times.json"
        (self.tmp / "repo").mkdir()

    def reader(self, history=None):
        return cw.Reader(
            self.tmp / "repo",
            now=lambda: 3000,
            proc_table_fn=dict,
            prs=type("P", (), {"get": lambda s, wait=False: {}})(),
            state_file=self.state,
            history_fn=lambda: history or {},
        )

    def test_stored_time_is_the_last_fallback_after_the_worktree_is_gone(self):
        wt = self.tmp / "repo"
        (wt / "tmp" / "gate").mkdir(parents=True)
        done = {"finished": 2000, "exit": 0, "steps": [{"name": "e2e", "state": "passed", "seconds": 1800}]}
        (wt / "tmp" / "gate" / "run.json").write_text(json.dumps(done))
        self.reader().snapshot()  # learns e2e = 1800 and writes it
        self.assertEqual(cw.load_step_times(self.state), {"e2e": (2000.0, 1800.0)})
        shutil.rmtree(wt / "tmp")  # the worktree is removed, the service restarts
        r = self.reader()
        self.assertEqual(r.seen_refs, {"e2e": (2000.0, 1800.0)})
        gdir = write_run(self.tmp / "other", args="--e2e", steps=E2E_STEPS)
        (gdir / "e2e.log").write_text("." * 10)
        g = cw.gate_state(
            self.tmp / "other",
            2100,
            [{"steps": [{"name": "e2e", "state": "passed", "seconds": 1800}]}],
            alive=lambda p: True,
        )
        self.assertEqual(g["eta_unknown"], [])
        self.assertAlmostEqual(g["eta_s"], 1800 - 197, delta=5)

    def test_failed_cut_short_and_unfinished_steps_are_never_learned(self):
        seen = {}
        cut = {"finished": 2000, "exit": 130, "steps": [{"name": "e2e", "state": "failed", "seconds": 40}]}
        open_run = {"finished": None, "steps": [{"name": "unit", "state": "passed", "seconds": 5}]}
        no_time = {"finished": 2000, "steps": [{"name": "unit", "state": "passed", "seconds": None}]}
        cw.remember_refs(seen, [cut, open_run, no_time])
        self.assertEqual(seen, {})
        self.assertEqual(cw.step_refs(cut, [open_run]), {"unit": 5})  # the per-checkout fallbacks are unchanged

    def test_a_cut_short_run_does_not_overwrite_the_stored_time(self):
        cw.save_step_times(self.state, {"e2e": (1000.0, 2400.0)})
        wt = self.tmp / "repo"
        (wt / "tmp" / "gate").mkdir(parents=True)
        cut = {"finished": 2500, "exit": 130, "steps": [{"name": "e2e", "state": "failed", "seconds": 40}]}
        (wt / "tmp" / "gate" / "run.json").write_text(json.dumps(cut))
        self.reader().snapshot()
        self.assertEqual(cw.load_step_times(self.state), {"e2e": (1000.0, 2400.0)})

    def test_unwritable_state_file_is_reported_and_the_monitor_carries_on(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("a file where a folder should be")
        self.state = blocker / "step-times.json"
        wt = self.tmp / "repo"
        (wt / "tmp" / "gate").mkdir(parents=True)
        done = {"finished": 2000, "exit": 0, "steps": [{"name": "unit", "state": "passed", "seconds": 600}]}
        (wt / "tmp" / "gate" / "run.json").write_text(json.dumps(done))
        r = self.reader()
        s = r.snapshot()
        self.assertTrue(any("cannot save step times" in e for e in s["errors"]))
        self.assertEqual(r.seen_refs["unit"], (2000, 600))  # still used in memory
        self.assertEqual(r.snapshot()["errors"], [])  # not repeated on every poll

    def test_damaged_state_file_is_ignored(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text('{"steps": {"unit": {"finished": "x"}, "e2e": 5, "ok": {"finished": 9, "seconds": 7}}}')
        self.assertEqual(cw.load_step_times(self.state), {"ok": (9.0, 7.0)})
        self.state.write_text("not json")
        self.assertEqual(cw.load_step_times(self.state), {})

    def test_state_file_location(self):
        old = {k: os.environ.get(k) for k in (cw.STATE_ENV, "XDG_STATE_HOME")}
        self.addCleanup(
            lambda: [os.environ.pop(k, None) if v is None else os.environ.update({k: v}) for k, v in old.items()]
        )
        os.environ.pop(cw.STATE_ENV, None)
        os.environ["XDG_STATE_HOME"] = "/x/state"
        self.assertEqual(cw.default_state_file(), Path("/x/state/sdr-ci-watch/step-times.json"))
        os.environ[cw.STATE_ENV] = "/y/t.json"
        self.assertEqual(cw.default_state_file(), Path("/y/t.json"))

    def test_jobq_whole_run_is_a_rough_last_resort(self):
        gdir = write_run(self.tmp, args="--e2e", steps=E2E_STEPS)
        (gdir / "e2e.log").write_text("." * 10)
        plain = cw.gate_state(self.tmp, 3400, [], alive=lambda p: True)
        self.assertIsNone(plain["eta_s"])
        g = cw.gate_state(self.tmp, 3400, [], alive=lambda p: True, history={"e2e": 4080, "plain": 900})
        self.assertTrue(g["eta_rough"])
        self.assertEqual(g["eta_unknown"], [])
        self.assertEqual(g["eta_s"], 4080 - 2400)
        row = {"name": "wt", "branch": "b", "head": "abcdef0", "subject": "s", "pr": None, "gate": g, "procs": []}
        text = cw.render_text(
            {"now": 3400, "errors": [], "headroom": cw.headroom(), "checkouts": [row], "recent": [], "jobq": []}
        )
        self.assertIn("rough: from jobq's last whole run", text)
        # a per-step time beats it
        g2 = cw.gate_state(
            self.tmp,
            3400,
            [{"steps": [{"name": "e2e", "state": "passed", "seconds": 2000}]}],
            alive=lambda p: True,
            history={"e2e": 4080},
        )
        self.assertFalse(g2.get("eta_rough"))

    def test_jobq_history_picks_newest_passed_gate_runs(self):
        jobs = [
            {"label": "sdr-gate-a", "exit": 0, "wall_s": 3000, "finished_at": 10, "cmd": ["scripts/check.sh", "--e2e"]},
            {"label": "sdr-gate-b", "exit": 0, "wall_s": 4000, "finished_at": 20, "cmd": ["scripts/check.sh", "--e2e"]},
            {"label": "sdr-gate-c", "exit": 130, "wall_s": 70, "finished_at": 30, "cmd": ["scripts/check.sh", "--e2e"]},
            {"label": "sdr-gate-d", "exit": 0, "wall_s": 800, "finished_at": 5, "cmd": ["scripts/check.sh"]},
            {"label": "sdr-gate-e", "exit": 0, "wall_s": 9, "finished_at": 50, "cmd": ["pytest", "-q"]},
            {"label": "other", "exit": 0, "wall_s": 9, "finished_at": 60, "cmd": ["scripts/check.sh"]},
        ]
        fake = self.tmp / "jobq"
        fake.write_text("#!/bin/sh\ncat <<'EOF'\n" + json.dumps(jobs) + "\nEOF\n")
        fake.chmod(0o755)
        self.assertEqual(cw.jobq_history(str(fake)), {"e2e": 4000, "plain": 800})
        self.assertEqual(cw.jobq_history(str(self.tmp / "missing")), {})


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class CheckSh(unittest.TestCase):
    """The real scripts/check.sh against fake ruff and pytest: tmp/gate/ is written and exit codes are kept."""

    def make_repo(self, pytest_exit):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "scripts").mkdir()
        shutil.copy(HERE.parent.parent / "scripts" / "check.sh", root / "scripts" / "check.sh")
        bindir = root / ".venv" / "bin"
        bindir.mkdir(parents=True)
        (bindir / "ruff").write_text('#!/bin/bash\necho ruff "$@"\n')
        # The collect step (--collect-only) always passes, so `pytest_exit` is what the test runs return.
        (bindir / "pytest").write_text(
            "#!/bin/bash\n"
            '[[ " $* " == *" --collect-only "* ]] && { echo "3 tests collected"; exit 0; }\n'
            f"echo '..F.   [ 50%]'\necho 'pytest '\"$@\"\nexit {pytest_exit}\n"
        )
        for f in bindir.iterdir():
            f.chmod(0o755)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        return root

    def run_gate(self, root, *args):
        return subprocess.run(
            ["bash", str(root / "scripts" / "check.sh"), *args], check=False, capture_output=True, text=True
        )

    def test_passing_run_writes_logs_and_run_json(self):
        root = self.make_repo(0)
        r = self.run_gate(root, "--e2e")
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout, r"pytest -q -n \d+ -m e2e")  # the terminal still gets the output
        gdir = root / "tmp" / "gate"
        run = json.loads((gdir / "run.json").read_text())
        self.assertEqual(run["exit"], 0)
        self.assertEqual(run["args"], "--e2e")
        self.assertEqual([s["name"] for s in run["steps"]], ["ruff-check", "ruff-format", "collect", "unit", "e2e"])
        self.assertTrue(all(s["state"] == "passed" for s in run["steps"]))
        self.assertIn("..F.", (gdir / "unit.log").read_text())
        self.run_gate(root)  # a second run keeps the first as last.json
        self.assertEqual(json.loads((gdir / "last.json").read_text())["args"], "--e2e")
        self.assertFalse((gdir / "e2e.log").exists())

    def test_failing_step_keeps_its_exit_code_and_stops(self):
        root = self.make_repo(3)
        r = self.run_gate(root, "--e2e")
        self.assertEqual(r.returncode, 3)
        run = json.loads((root / "tmp" / "gate" / "run.json").read_text())
        self.assertEqual(run["exit"], 3)
        self.assertEqual([s["state"] for s in run["steps"]], ["passed", "passed", "passed", "failed"])
        g = cw.gate_state(root, run["finished"] + 5, [])
        self.assertEqual((g["state"], g["counts"]["failed"]), ("failed", 1))


class ExpectedSteps(unittest.TestCase):
    def test_the_gate_flags_add_slow_then_e2e(self):
        base = ["ruff-check", "ruff-format", "collect", "unit"]
        self.assertEqual(cw.expected_steps(""), base)
        self.assertEqual(cw.expected_steps("--e2e"), base + ["e2e"])
        self.assertEqual(cw.expected_steps("--e2e --slow"), base + ["slow", "e2e"])


if __name__ == "__main__":
    unittest.main()
