"""The capture marking gesture runs without a browser or server."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_zoom_clamping_and_cancelled_gestures():
    script = f"""
import {{createAxis}} from "{WEB / "plots/axis.js"}";
import {{markTime, attachMarkGestures}} from "{WEB / "plots/mark-gestures.js"}";
const axis = createAxis(0, 20); axis.setView(5, 15);
const rect = {{left: 100, width: 200}};
const handlers = {{}};
const el = {{addEventListener: (n, f) => handlers[n] = f, removeEventListener: () => {{}}, setPointerCapture: () => {{}}}};
const previews = [], completed = [];
const detach = attachMarkGestures(el, axis, {{getBoundingClientRect: () => rect}}, p => previews.push(p), p => completed.push(p));
const fire = (type, pointerId, clientX) => handlers[type]({{type, pointerId, clientX}});
fire('pointerdown', 1, 120); fire('pointermove', 1, 350); fire('pointerup', 1, 350);
fire('pointerdown', 1, 130); fire('pointercancel', 1, 150);
fire('pointerdown', 1, 130); fire('pointerdown', 2, 160); fire('pointerup', 2, 160); fire('pointerup', 1, 200);
fire('pointerdown', 1, 140); fire('pointerup', 1, 140); fire('pointerdown', 1, 180); fire('pointerup', 1, 180);
const left = markTime(axis, rect, 0), right = markTime(axis, rect, 500);
fire('pointerdown', 1, 140); fire('pointerup', 1, 140); axis.setView(6, 16);
fire('pointerdown', 1, 180); fire('pointerup', 1, 180); axis.setView(5, 15);
fire('pointerdown', 1, 120); fire('pointermove', 1, 175); axis.setView(6, 16); fire('pointerup', 1, 175);
fire('pointerdown', 1, 120); fire('lostpointercapture', 1, 150); fire('pointerup', 1, 175);
detach();
console.log(JSON.stringify({{left, right, completed, previews}}));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert (data["left"], data["right"]) == (5, 15)
    assert data["completed"] == [{"t0": 6, "t1": 15}, {"t0": 7, "t1": 9}]
    assert data["previews"][0] == {"t0": 6, "t1": 15}


def test_span_preview_and_pinned_requests():
    script = f"""
import assert from "node:assert/strict";
import {{manualRequest, readSpan, replacedDetections, spanFields}} from "{WEB / "manual-keyup-model.js"}";
const span = readSpan({{start: "0", end: "2.5"}});
assert.deepEqual(span, {{t0: 0, t1: 2.5}});
assert.deepEqual(spanFields(span), {{start: "0", end: "2.5"}});
for (const fields of [{{start: "", end: "2"}}, {{start: "2", end: "2"}}, {{start: "Infinity", end: "3"}}]) {{
  assert.equal(readSpan(fields), null);
}}
const revision = {{keyups: [{{t0: 0, t1: 1}}, {{t0: 1, t1: 2, manual: "other"}}, {{t0: 2.5, t1: 3}}],
  suppressed_keyups: [{{t0: 1.3, t1: 1.6}}]}};
assert.equal(replacedDetections(revision, span), 2);
const calls = [];
const fake = (status, data) => async (url, options) => {{
  calls.push([url, options.method, JSON.parse(options.body)]);
  return {{status, json: async () => data}};
}};
assert.deepEqual(await manualRequest(fake(202, {{manual: "id"}}), "p/r", 3, null, span), {{manual: "id"}});
assert.deepEqual(await manualRequest(fake(202, {{manual: "id"}}), "p/r", 4, "id", span), {{manual: "id"}});
assert.deepEqual(await manualRequest(fake(202, {{}}), "p/r", 5, "id", null), {{manual: null}});
assert.deepEqual(calls, [
  ["api/runs/p/r/manual-keyups", "POST", {{base_rev: 3, ...span}}],
  ["api/runs/p/r/manual-keyups/id", "PUT", {{base_rev: 4, ...span}}],
  ["api/runs/p/r/manual-keyups/id", "DELETE", {{base_rev: 5}}]
]);
const error = (status, data) => manualRequest(fake(status, data), "p/r", 3, null, span);
assert.match((await error(409, {{reason: "busy"}})).error, /already running/);
assert.match((await error(409, {{reason: "stale"}})).error, /latest results/);
assert.match((await error(409, {{reason: "unfinished"}})).error, /recording and analysis/);
assert.equal((await error(422, {{error: "The marked span crosses a recorder gap."}})).error,
  "The marked span crosses a recorder gap.");
assert.match((await error(503, {{}})).error, /Try again/);
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
