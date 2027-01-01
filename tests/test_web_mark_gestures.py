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


def test_span_preview_and_staged_requests():
    script = f"""
import assert from "node:assert/strict";
import {{readSpan, replacedDetections, spanFields}} from "{WEB / "manual-keyup-model.js"}";
const span = readSpan({{start: "0", end: "2.5"}});
assert.deepEqual(span, {{t0: 0, t1: 2.5}});
assert.deepEqual(spanFields(span), {{start: "0", end: "2.5"}});
for (const fields of [{{start: "", end: "2"}}, {{start: "2", end: "2"}}, {{start: "Infinity", end: "3"}}]) {{
  assert.equal(readSpan(fields), null);
}}
const revision = {{keyups: [{{t0: 0, t1: 1}}, {{t0: 1, t1: 2, manual: "other"}}, {{t0: 2.5, t1: 3}}],
  suppressed_keyups: [{{t0: 1.3, t1: 1.6}}]}};
assert.equal(replacedDetections(revision, span), 2);
import {{ changeMark, changePreviewMode, gapPosition, gapStops, previewKey, reviewBody, reviewItems }} from "{WEB / "review-model.js"}";
assert.deepEqual(gapStops.slice(0,6), [10,20,30,40,50,60]);
assert.equal(gapStops.at(-1),10000);
gapStops.forEach((stop,i) => assert.equal(gapPosition(stop),i));
assert.equal(gapStops[gapPosition(520)],500);
assert.equal(gapStops[gapPosition(530)],550);
const base = {{keyups: [{{n:1,t0:0,t1:1,manual:"id"}}]}};
let edits = changeMark({{id:"draft",choices:{{2:"m17"}}}},base,"new",span);
edits = changeMark(edits,base,"id",null);
assert.equal(reviewItems(edits,base).length, 3);
assert.deepEqual(reviewBody(3,edits), {{
  base_rev:3, draft_id:"draft", changes:[{{number:2, analyser:"m17"}}],
  marks:[{{id:"new", new:true, ...span}}], remove:["id"], detector:null, detected:[]
}});
edits = changeMark(edits,base,"new",null);
assert.deepEqual(reviewBody(3, edits).marks, []);
edits = changeMark(edits,base,"id",{{t0:0,t1:1}});
assert.equal(reviewItems(edits,base).length,1);
const row = {{span:{{segment:2,start:15,stop:35}},t0:0.2,analyser:"dmr"}};
edits.detected = {{[previewKey(row)]:row}};
assert.deepEqual(reviewBody(3,edits).detected,[{{span:row.span,analyser:"dmr"}}]);
const original = {{keyups:[{{n:7}}]}};
const named = changePreviewMode({{}},original,{{...row,base_number:7}},"m17");
assert.deepEqual(named,{{choices:{{7:"m17"}}}});
assert.deepEqual(changePreviewMode(named,original,{{...row,base_number:7}},null),{{choices:{{}}}});
const fresh = changePreviewMode({{}},original,{{...row, analyser:null}},"m17");
assert.deepEqual(changePreviewMode(fresh,original,{{...row,analyser:"m17"}},null),{{detected:{{}}}});
const undo = reviewItems(edits,base).at(-1).undo;
assert.deepEqual(reviewBody(3,{{...edits,...undo}}).detected,[]);
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
