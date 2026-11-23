"""The pure helpers behind the action console (web/run-model.js) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_model(source: str):
    script = f"""
import {{ adoptTail, clockScale, cueLabel, firmwareChecked, isCurrent, mergeOutput, plainLine, railEntries, railStatus }} from "{WEB / "run-model.js"}";
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_job_batches_extend_the_lines_and_the_last_200_are_kept():
    result = run_model("""
let held = null;
held = mergeOutput(held, { from_line: 0, lines: ["a", "b"] });
held = mergeOutput(held, { from_line: 2, lines: ["c"] });
const middle = JSON.stringify(held);
const many = mergeOutput(null, { from_line: 0, lines: Array.from({ length: 450 }, (_, i) => "l" + i) });
console.log(JSON.stringify({ middle: JSON.parse(middle), count: many.lines.length, from: many.from, last: many.lines.at(-1) }));
""")
    assert result["middle"] == {"from": 0, "lines": ["a", "b", "c"], "gap": False, "done": False, "exit": None}
    assert (result["count"], result["from"], result["last"]) == (200, 250, "l449")


def test_a_missed_batch_is_a_gap_and_an_overlapping_one_is_not_doubled():
    result = run_model("""
const held = mergeOutput(null, { from_line: 0, lines: ["a", "b"] });
const gap = mergeOutput(held, { from_line: 5, lines: ["x"] });
const overlap = mergeOutput(held, { from_line: 1, lines: ["b", "c"] });
const late = mergeOutput(null, { from_line: 7, lines: ["x"] });
console.log(JSON.stringify({ gap, overlap, late }));
""")
    assert result["gap"]["gap"] is True and result["gap"]["lines"] == ["a", "b"]
    assert result["overlap"]["lines"] == ["a", "b", "c"]
    assert result["late"]["gap"] is True and result["late"]["lines"] == []  # joined mid-way: read the tail


def test_the_final_message_carries_the_exit_code():
    result = run_model("""
let held = mergeOutput(null, { from_line: 0, lines: ["a"] });
held = mergeOutput(held, { from_line: 1, lines: [], exit: 3, status: "failed" });
console.log(JSON.stringify(held));
""")
    assert result["done"] is True and result["exit"] == 3


def test_a_tail_read_does_not_replace_newer_lines_from_the_socket():
    result = run_model("""
const live = mergeOutput(null, { from_line: 0, lines: ["a", "b", "c"] });
const kept = adoptTail(live, { from_line: 0, lines: ["a", "b"], exit: null, status: "running" });
const fresh = adoptTail(null, { from_line: 4, lines: ["e"], exit: 0, status: "ok" });
console.log(JSON.stringify({ kept, fresh }));
""")
    assert result["kept"]["lines"] == ["a", "b", "c"]
    assert result["fresh"] == {"from": 4, "lines": ["e"], "gap": False, "done": True, "exit": 0}


def test_the_clock_scale_is_the_last_time_else_60_and_stretches():
    result = run_model("""
console.log(JSON.stringify({
  last: clockScale({ trackS: 39.6, cue: 5, elapsed: 4 }),
  none: clockScale({ trackS: null, cue: 5, elapsed: 4 }),
  long: clockScale({ trackS: 39.6, cue: 5, elapsed: 41 }),
  cue: clockScale({ trackS: 3, cue: 20, elapsed: 1 }),
}));
""")
    assert result["last"] == {"total": 39.6, "note": "scale: last time 39.6 s"}
    assert result["none"] == {"total": 60, "note": "scale: 60 s"}
    assert result["long"]["total"] == 50 and result["long"]["note"] == "scale: 50 s"
    assert result["cue"]["total"] == 30  # wide enough to show the cue


def test_the_cue_label_is_the_cue_text_else_cue():
    result = run_model("""
console.log(JSON.stringify([cueLabel("press OK", 5), cueLabel(null, 5), cueLabel("", 2.5)]));
""")
    assert result == ["press OK · 5 s", "cue · 5 s", "cue · 2.5 s"]


def test_a_line_loses_colour_codes_and_carriage_returns():
    assert run_model('console.log(JSON.stringify(plainLine("\\u001b[31mred\\u001b[0m text\\r")));') == "red text"


def test_the_firmware_pin_is_checked_only_by_a_passing_check_that_used_it():
    result = run_model("""
const steps = [
  { step_id: "layout", block: "check", status: "overridden", override: {}, action: { firmware: true, status: "failed" }, wall_end: 10 },
  { step_id: "other", block: "check", status: "done", action: { firmware: false, status: "ok" }, wall_end: 11 },
  { step_id: "prompt", block: "prompt", status: "done", wall_end: 12 },
];
const none = firmwareChecked(steps);
steps.push({ step_id: "layout", block: "check", status: "done", action: { firmware: true, status: "ok" }, wall_end: 20 });
console.log(JSON.stringify({ none, found: firmwareChecked(steps) }));
""")
    assert result["none"] is None
    assert result["found"] == {"id": "layout", "at": 20}


def test_the_rail_tells_a_redone_attempt_from_an_overridden_check_and_counts_redos_by_attempt():
    result = run_model("""
const steps = [{ id: "c", block: "check", text: "C" }, { id: "a", block: "action", text: "A" }];
const instances = [
  { uid: "c#1", step_id: "c", status: "overridden", override: { at: "x" } },
  { uid: "a#1", step_id: "a", status: "failed" },
  { uid: "a#2", step_id: "a", status: "active" },
];
const entries = railEntries(steps, instances);
const waiting = railEntries([{ id: "c", block: "check", text: "C", group: "G" }, { id: "d", block: "check", text: "D", group: "G" }],
  [{ uid: "c#1", step_id: "c", status: "failed" }, { uid: "d#1", step_id: "d", status: "pending" }]);
console.log(JSON.stringify({
  current: ["active", "failed", "timeout", "done", "skipped", "pending", "overridden"].map((status) => isCurrent({ status })),
  groupOpen: waiting[0].active,
  statuses: instances.map(railStatus),
  redone: entries.map((entry) => entry.rows[0].redone),
  done: entries.map((entry) => entry.done),
}));
""")
    assert result["current"] == [True, True, True, False, False, False, False]  # a failed step is still the one in hand
    assert result["groupOpen"] is True
    assert result["statuses"] == ["bypassed", "failed", "active"]
    assert result["redone"] == [0, 1]
    assert result["done"] == [1, 0]
