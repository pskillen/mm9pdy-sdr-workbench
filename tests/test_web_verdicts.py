"""The pure verdict helpers of the page (no DOM) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f'import {{ voteText, byWorst, countsText, clipText, isClipped, clippedSummary }} from "{WEB / "verdict-model.js"}";\n{source}'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_vote_reads_as_verdict_source_reason_and_an_error_never_reads_as_a_verdict():
    found = run_module("""
const ok = { status: "ok", verdict: "fail", source: "seq-increments", reason: "seq 14, expected 13" };
const bad = { status: "error", verdict: null, source: "rx-matches-air", reason: "ZeroDivisionError" };
console.log(JSON.stringify([voteText(ok), voteText(bad)]));
""")
    assert found == ["fail: seq-increments: seq 14, expected 13", "error: rx-matches-air: ZeroDivisionError"]


def test_votes_sort_worst_first_with_errors_last():
    found = run_module("""
const votes = [
  { status: "ok", verdict: "pass", source: "p" }, { status: "error", source: "e" },
  { status: "ok", verdict: "unrated", source: "u" }, { status: "ok", verdict: "fail", source: "f" },
  { status: "ok", verdict: "warn", source: "w" },
];
console.log(JSON.stringify([...votes].sort(byWorst).map((v) => v.source)));
""")
    assert found == ["f", "w", "u", "p", "e"]


def test_counts_keep_errors_apart_from_verdicts():
    found = run_module("""
console.log(JSON.stringify([
  countsText({ pass: 1, fail: 1 }, { analysers: 2, tests: 0 }),
  countsText({ pass: 0, warn: 0, fail: 0, unrated: 3 }, { analysers: 1, tests: 1 }),
  countsText(undefined, undefined),
]));
""")
    assert found == [
        "1 pass · 0 warn · 1 fail · 0 unrated · 2 analyser errors",
        "0 pass · 0 warn · 0 fail · 3 unrated · 1 analyser error · 1 test error",
        "0 pass · 0 warn · 0 fail · 0 unrated",
    ]


def test_a_clipped_key_up_reads_as_clip_percent_and_the_run_counts_them():
    found = run_module("""
const rows = [
  { values: { clip_frac: 0.052 } }, { values: { clip_frac: 0.01 } }, { values: { clip_frac: 0.5 }, superseded: true },
  { values: { clip_frac: 0.02 } }, { values: {} },
];
console.log(JSON.stringify([
  isClipped(0.052), isClipped(0.01), isClipped(undefined), clipText(0.052), clippedSummary(rows),
  clippedSummary([rows[0]]), clippedSummary([rows[1]]), clippedSummary(undefined),
]));
""")
    assert found == [True, False, False, "clip 5.2 %", "2 key-ups clipped", "1 key-up clipped", None, None]
