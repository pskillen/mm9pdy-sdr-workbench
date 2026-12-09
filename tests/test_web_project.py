"""The Project view's pure helpers (web/project-model.js) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f'import * as model from "{WEB / "project-model.js"}";\n{source}'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_steps_group_by_their_display_group_and_keep_order():
    result = run_module("""
const steps = [
  {id: "a"}, {id: "b", group: "G1"}, {id: "c", group: "G1"}, {id: "d"}, {id: "e", group: "G1"}, {id: "f", group: "G2"},
];
console.log(JSON.stringify(model.groupSteps(steps).map((entry) => [entry.group, entry.steps.map((s) => s.id)])));
""")
    assert result == [[None, ["a"]], ["G1", ["b", "c"]], [None, ["d"]], ["G1", ["e"]], ["G2", ["f"]]]


def test_step_facts_say_what_each_block_adds():
    result = run_module("""
const f = model.stepFacts;
console.log(JSON.stringify([
  f({block: "timer", seconds: 20}),
  f({block: "timer", seconds: 5, auto_start: true, auto_advance: true}),
  f({block: "prompt", expect: {keyups: 1}}),
  f({block: "prompt", expect: {keyups: 3}}),
  f({block: "prompt", expect: {keyups: 2}, auto_advance: true, advance_after_s: 1.5}),
  f({block: "action", action: "send6", cue_s: 5, cue_text: "press OK", confirm: "Sure?"}),
  f({block: "check", action: "link-up"}),
  f({block: "input", fields: [{name: "rx"}, {name: "seq"}], bind: "latest-keyup"}),
  f({block: "set-tags", tags: {radio: "A", rate: 450}, silent: true}),
  f({block: "set-tags", choose: {variant: ["x"]}}),
  f({block: "analyse", analysers: [], tests: []}),
]));
""")
    assert result == [
        ["20 s"],
        ["5 s", "starts by itself", "moves on at zero"],
        ["expects 1 key-up"],
        ["expects 3 key-ups"],
        ["expects 2 key-ups", "moves on 1.5 s after the key-ups"],
        ["runs send6", "cue at 5 s “press OK”", "asks first"],
        ["runs link-up"],
        ["rx, seq · bound to latest-keyup"],
        ["radio=A rate=450", "silent"],
        ["choose variant"],
        ["everything"],
    ]


def test_placeholders_in_an_argument_are_marked_apart():
    result = run_module("""
console.log(JSON.stringify([
  model.argvSegments("{run_dir}/pull/{variant}"), model.argvSegments("plain"), model.argvSegments("--fs"),
]));
""")
    assert result[0] == [
        {"text": "{run_dir}", "ph": True},
        {"text": "/pull/", "ph": False},
        {"text": "{variant}", "ph": True},
    ]
    assert result[1] == [{"text": "plain", "ph": False}]


def test_the_recording_window_and_applies_read_in_plain_words():
    result = run_module("""
console.log(JSON.stringify([
  model.recordingWindow({from: "boot", to: "back", stop_after_s: 5, max_s: 300}),
  model.recordingWindow({max_s: 3600}),
  model.appliesText(null), model.appliesText({scope: "run"}), model.appliesText({tags: {kind: "data"}, steps: ["a"]}),
  model.formatBandwidth(12500), model.formatBandwidth(25000), model.formatBandwidth(500), model.formatBandwidth(null),
]));
""")
    assert result == [
        "from boot · to back · stop after 5 s · max 300 s",
        "from start · to end · stop at once · max 3600 s",
        "every key-up",
        "the whole run",
        "tags kind=data · steps a",
        "12.5 kHz",
        "25 kHz",
        "500 Hz",
        "",
    ]


def test_the_pin_state_follows_the_servers_read_only_verdict():
    result = run_module("""
const good = model.pinState({workbench: ">=0.1,<0.2", read_only: false, firmware: {name: "fw", expects: "1", commit: "abc", note: "n"}}, "0.1.3");
const bad = model.pinState({workbench: ">=9,<10", read_only: true, reason: "made for workbench >=9,<10", changed_on_disk: true}, "0.1.3");
console.log(JSON.stringify([good, bad, model.pinState(null, "0.1.3"),
  model.pickSection("tests", ["overview", "tests"]), model.pickSection("zzz", ["overview", "tests"])]));
""")
    good, bad, none, picked, fallback = result
    assert good["ok"] and good["running"] == "0.1.3" and good["firmware"] == {"text": "fw 1", "detail": "abc, n"}
    assert (
        not bad["ok"] and bad["reason"] == "made for workbench >=9,<10" and bad["changed"] and bad["firmware"] is None
    )
    assert none is None and picked == "tests" and fallback == "overview"
