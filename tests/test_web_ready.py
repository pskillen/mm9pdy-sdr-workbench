"""The Ready card's pure helpers (web/run-model.js) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f'import * as model from "{WEB / "run-model.js"}";\n{source}'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_facts_count_steps_keyups_and_questions():
    result = run_module("""
const steps = [
  {block: "set-tags"}, {block: "prompt", expect: {keyups: 1}}, {block: "prompt"}, {block: "set-tags"},
  {block: "prompt", expect: {keyups: 1}}, {block: "input"}, {block: "analyse"},
];
console.log(JSON.stringify([model.timelineFacts(steps), model.factsLine(model.timelineFacts(steps))]));
""")
    assert result == [{"steps": 7, "keyups": 2, "questions": 1}, "7 steps · 2 key-ups · 1 question"]


def test_facts_leave_out_zero_parts_and_use_singular_forms():
    result = run_module("""
const line = (steps) => model.factsLine(model.timelineFacts(steps));
console.log(JSON.stringify([
  line([{block: "timer"}, {block: "analyse"}]),
  line([{block: "input"}]),
  line([{block: "prompt", expect: {keyups: 1}}]),
  line([{block: "prompt", expect: {keyups: 3}}, {block: "input"}, {block: "input"}]),
  line([]),
]));
""")
    assert result == [
        "2 steps",
        "1 step · 1 question",
        "1 step · 1 key-up",
        "3 steps · 3 key-ups · 2 questions",
        "0 steps",
    ]
