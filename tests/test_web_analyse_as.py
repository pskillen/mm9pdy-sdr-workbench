"""The Analyse-as browser model runs without a browser or server."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source):
    script = f'import {{ analyseAsError, analyseAsRequest, changeChoice, choiceBatch, choicesPublished, editBlocked, matchEditedKeyup }} from "{WEB / "analyse-as-model.js"}";\n{source}'
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_error_messages_and_identity_after_show():
    result = run_module("""
const rows = {keyups: [{n: 2, t0: 9, t1: 10}, {n: 4, manual: "id-a"}, {n: 7, manual: "id-b"}]};
console.log(JSON.stringify({
  busy: analyseAsError(409, "busy"),
  stale: analyseAsError(409, "stale"),
  unfinished: analyseAsError(409, "unfinished"),
  invalid: analyseAsError(422),
  detected: matchEditedKeyup({n: 2, t0: 1, t1: 2}, rows).n,
  manual: matchEditedKeyup({n: 2, manual: "id-b"}, rows).n,
  missing: matchEditedKeyup({n: 2, manual: "missing"}, rows),
}));
""")
    assert result == {
        "busy": "An analysis is already running. Wait for it to finish.",
        "stale": "Results changed. Show the latest results and try again.",
        "unfinished": "Wait for the analysis to finish before choosing a mode.",
        "invalid": "That analyser is not available for this key-up.",
        "detected": 2,
        "manual": 7,
        "missing": None,
    }


def test_request_lists_modes_and_sends_pinned_choice_and_clear():
    result = run_module("""
const calls = [];
const fetcher = async (path, init) => { calls.push({path, init}); return {ok: true, json: async () => ({analysers: ["fm", "p25"]})}; };
const path = "api/runs/demo/run/revs/3/keyups/2/analysers";
const choices = await analyseAsRequest(fetcher, path);
await analyseAsRequest(fetcher, "api/runs/demo/run/keyups/2/analyse-as", {base_rev: 3, analyser: "fm"});
await analyseAsRequest(fetcher, "api/runs/demo/run/keyups/2/analyse-as", {base_rev: 3, analyser: null});
const failed = await analyseAsRequest(async () => {throw Error("offline");}, path);
console.log(JSON.stringify({choices, calls, failed}));
""")
    assert result["choices"]["data"]["analysers"] == ["fm", "p25"]
    assert result["calls"][0]["init"] == {"cache": "no-store"}
    for call, analyser in zip(result["calls"][1:], ["fm", None], strict=True):
        assert call["init"]["method"] == "PUT"
        assert json.loads(call["init"]["body"]) == {"base_rev": 3, "analyser": analyser}
    assert result["failed"]["error"] == "Could not load analysers. Try again."


def test_edit_is_blocked_during_recording_and_queued_or_running_job():
    result = run_module("""
const rec = {state: "recording", run: {project: "p", id: "r"}};
console.log(JSON.stringify([
  editBlocked(rec, null, "p/r"), editBlocked(rec, null, "p/other"),
  editBlocked(null, {status: "queued"}, "p/r"), editBlocked(null, {status: "running"}, "p/r"),
  editBlocked(null, {status: "done"}, "p/r"), editBlocked({state: "idle"}, null, "p/r"),
]));
""")
    assert result == [True, False, True, True, False, False]


def test_pending_changes_distinguish_automatic_from_undo_and_keep_the_last_pick():
    result = run_module("""
const first = {n: 1, analyse_as: {analyser: "nxdn"}};
const other = {n: 3};
const clear = changeChoice({}, first, null);
const both = changeChoice(clear, other, "dmr");
const corrected = changeChoice(both, other, "p25");
const undo = changeChoice(corrected, first, "nxdn");
console.log(JSON.stringify([choiceBatch(7, corrected), undo, changeChoice(undo, other, null), clear]));
""")
    assert result == [
        {"base_rev": 7, "changes": [{"number": 1, "analyser": None}, {"number": 3, "analyser": "p25"}]},
        {"3": "p25"},
        {},
        {"1": None},
    ]


def test_missed_job_notification_needs_the_same_keyups_and_all_the_requested_choices():
    result = run_module("""
const detected = {n: 1, t0: 1, t1: 3};
const manual = {n: 2, t0: 5, t1: 6, manual: "span"};
const forced = {analyser: "fm"};
const base = {keyups: [{...detected, analyse_as: forced}, manual]};
const applied = {...manual, analyse_as: forced};
const check = (...keyups) => choicesPublished(base, {keyups}, {1: null, 2: "fm"});
console.log(JSON.stringify([
  check(detected, applied), check(detected, manual), check(detected), check({...detected, t0: 0}, applied),
  check(detected, {...applied, manual: "new-span"}), check({...detected, manual: "new-span"}, applied),
]));
""")
    assert result == [True, False, False, False, False, False]
