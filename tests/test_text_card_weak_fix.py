"""Weak TEXT card values retain their meaning and warning presentation."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from workbench.analysis.builtins import text5rm
from workbench.analysis.text_results import run


def test_weak_packet_card_values():
    packet = {"kind": "5rm", "result": {"ok": True, "text": "BAR"}, "weak": True, "t_start_s": 0, "t_end_s": 1}
    key = SimpleNamespace(text_scan=[packet], t0=0, a0=0, a1=48000, rate=48000)
    values = run(text5rm, key, "5rm", False)["values"]
    assert values["text5rm_ok"] is True
    assert values["text5rm_weak"] is True


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_weak_card_presentation():
    module = Path(__file__).resolve().parents[1] / "web" / "text-card-values.js"
    script = f'''import {{ textCardValue }} from "{module}";
const weak = {{text5rm_ok: true, text5rm_weak: true}};
console.log(JSON.stringify([textCardValue("text5rm_ok", true, weak, "text5rm"), textCardValue("text5rm_weak", true, weak, "text5rm"), textCardValue("text5rm_ok", true, {{text5rm_weak: false}}, "text5rm"), textCardValue("other", true, weak, "text5rm"), textCardValue("text5rm_ok", true, weak, "other")]));'''
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        {"label": "ok (weak)", "className": "badge badge-warn"},
        {"label": "weak", "className": "badge badge-warn"},
        None,
        None,
        None,
    ]
