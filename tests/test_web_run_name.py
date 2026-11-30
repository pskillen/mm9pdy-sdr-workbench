"""The naming rule for a run (web/run-name.js) runs under Node."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def parts(row: str) -> dict:
    script = f"""
import {{ nameParts }} from "{WEB / "run-name.js"}";
console.log(JSON.stringify(nameParts({row})));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={**os.environ, "TZ": "UTC"},
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


STARTED = 'started: "2026-11-22T03:25:10+00:00"'


def test_a_labelled_free_run():
    got = parts(f'{{ project: "p", project_name: "Mic gain", kind: "free", label: "Quiet voice", {STARTED} }}')
    assert got["text"] == "Mic gain › Free run › Quiet voice"
    assert got["title"] == "Free run › Quiet voice"


def test_an_unlabelled_free_run_is_named_by_when():
    got = parts(f'{{ project: "p", project_name: "Mic gain", kind: "free", label: "", {STARTED} }}')
    assert got["text"] == "Mic gain › Free run · 03:25"
    assert got["time"] == "03:25"


def test_a_labelled_guided_run():
    row = f'{{ project: "p", project_name: "Mic gain", kind: "timeline", timeline: {{ id: "ab", name: "Mic gain A/B" }}, label: "Take 2", {STARTED} }}'
    assert parts(row)["text"] == "Mic gain › Mic gain A/B › Take 2"


def test_an_unlabelled_guided_run_is_named_by_its_guide_and_when():
    row = f'{{ project: "p", project_name: "Mic gain", kind: "timeline", timeline: {{ id: "ab", name: "Mic gain A/B" }}, {STARTED} }}'
    assert parts(row)["text"] == "Mic gain › Mic gain A/B · 03:25"


def test_a_guided_run_whose_guide_has_no_name():
    row = f'{{ project: "p", project_name: "Mic gain", kind: "timeline", timeline: {{ id: null, name: null }}, {STARTED} }}'
    assert parts(row)["text"] == "Mic gain › Guided run · 03:25"


def test_a_row_without_a_project_name_falls_back_to_the_project_id():
    got = parts(f'{{ project: "mic-gain-ab", kind: "free", {STARTED} }}')
    assert got["project"] == "mic-gain-ab"
    assert got["text"] == "mic-gain-ab › Free run · 03:25"
