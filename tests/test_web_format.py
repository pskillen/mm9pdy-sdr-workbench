"""The plain-words formatting helpers (web/format.js) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f'import * as format from "{WEB / "format.js"}";\n{source}'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_bytes_lengths_and_frequencies_read_in_plain_units():
    result = run_module("""
const { formatBytes, formatLength, formatFrequency } = format;
console.log(JSON.stringify([
  formatBytes(0), formatBytes(1023), formatBytes(1536), formatBytes(7.61 * 2 ** 20), formatBytes(10 * 2 ** 30),
  formatBytes(null), formatLength(12.94), formatLength(754), formatLength(5000), formatLength(null),
  formatFrequency(433400000), formatFrequency(null), formatFrequency(0),
]));
""")
    assert result == [
        "0 B", "1023 B", "1.50 KB", "7.61 MB", "10.0 GB", "—", "12.9 s", "12:34", "1:23:20", "—",
        "433.400 MHz", "", "",
    ]  # fmt: skip


def test_gauge_shares_never_add_up_to_more_than_the_whole_bar():
    result = run_module("""
const { gaugeShares } = format;
console.log(JSON.stringify({
  small: gaugeShares({ default: 100, other: 300 }, 1000),
  over: gaugeShares({ a: 900, b: 900 }, 1000),
  empty: gaugeShares({ a: 0 }, 1000),
  nocap: gaugeShares({ a: 5 }, 0),
}));
""")
    assert [(s["project"], s["percent"]) for s in result["small"]] == [("default", 10), ("other", 30)]
    assert sum(s["percent"] for s in result["over"]) == 100
    assert result["empty"] == [] and result["nocap"] == []
