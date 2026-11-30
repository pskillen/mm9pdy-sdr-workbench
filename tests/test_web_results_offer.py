"""`resultsOffer` (web/run-model.js) says what a run's card offers next, run under Node when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def offer(job=None, notice=None, shown=None, key="p/r1"):
    script = (
        f'import {{ resultsOffer }} from "{WEB / "run-model.js"}";\n'
        f"console.log(JSON.stringify(resultsOffer({json.dumps({'job': job, 'notice': notice, 'shown': shown, 'key': key})})));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_queued_or_running_job_of_this_run_is_analysing():
    assert offer(job={"run": "p/r1", "status": "queued"})["state"] == "analysing"
    assert offer(job={"run": "p/r1", "status": "running"})["state"] == "analysing"


def test_a_job_of_another_run_or_a_finished_job_is_not_analysing():
    assert offer(job={"run": "p/other", "status": "running"})["state"] == "none"
    assert offer(job={"run": "p/r1", "status": "done"})["state"] == "none"


def test_a_notice_for_a_revision_not_on_screen_is_ready():
    assert offer(notice={"run": "p/r1", "rev": 2}) == {"state": "ready", "rev": 2}
    assert offer(notice={"run": "p/r1", "rev": 3}, shown={"run": "p/r1", "rev": 2}) == {"state": "ready", "rev": 3}


def test_a_notice_for_another_run_is_ignored():
    assert offer(notice={"run": "p/other", "rev": 2})["state"] == "none"
    assert offer(notice={"run": "p/r1", "rev": 2}, shown={"run": "p/other", "rev": 2})["state"] == "ready"


def test_the_newest_revision_on_screen_is_shown():
    assert offer(shown={"run": "p/r1", "rev": 2}) == {"state": "shown", "rev": 2}
    assert offer(notice={"run": "p/r1", "rev": 2}, shown={"run": "p/r1", "rev": 2}) == {"state": "shown", "rev": 2}


def test_without_a_run_nothing_is_offered():
    assert offer(key=None)["state"] == "none"
