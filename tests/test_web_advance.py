"""The words of a step that moves itself on (web/run-model.js `advanceText`), run under Node when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_a_key_up_prompt_says_what_it_waits_for_counts_down_and_pauses():
    script = f"""
import {{ advanceText }} from "{WEB / "run-model.js"}";
const base = {{block: "prompt", auto_advance: true, advance_after_s: 2, expect: {{keyups: 2}}}};
console.log(JSON.stringify([
  advanceText(base, 0),
  advanceText({{...base, expect: {{keyups: 1}}}}, 0),
  advanceText({{...base, advance_at: 1001.6}}, 1000_000),
  advanceText({{...base, advance_at: 999}}, 1000_000),
  advanceText({{...base, advance_left: 0.5}}, 0),
]));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        "Moves on 2 s after key-up 2 of 2",
        "Moves on 2 s after the key-up",
        "Moving on in 1.6 s",
        "Moving on in 0.0 s",
        "Paused while the radio is keyed · 0.5 s left",
    ]
