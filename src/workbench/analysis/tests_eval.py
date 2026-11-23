"""Evaluate a project's tests over one analysis revision and write `tests.json`.

Two kinds of test (docs/reference/expressions.md, docs/reference/python-tests.md):

- **threshold** tests are one-line expressions in `project.json`, parsed by `workbench.project.expr` and evaluated
  here, in this process. They are cheap and never run project code.
- **python** tests are `tests/<name>.py` files with `check(keyup, run)`, run through the same process harness as a
  project's own analysers (`plugins.run_plugin`, entry `check`): same isolation, limits, scratch directory and output
  re-check. A mid-run (provisional) revision runs threshold tests only, so it never competes with the recorder.

`tests.json`: `{rev, provisional, tests: [{id, kind}], skipped: [{id, why}], keyups: {n: {verdict, votes}}, run:
{computed, votes, counts, errors}}`. Analyser results are never touched; tests can be re-run alone on a revision
(`retest`).
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import replace
from pathlib import Path

from workbench.analysis import plugins
from workbench.analysis.external import ExternalSet
from workbench.analysis.verdicts import RATED, Vote, roll_up, worse
from workbench.project import expr
from workbench.sdk.run import _same
from workbench.store.paths import PathError, inside

PYTHON_TEST_TIMEOUT_S = 30.0
_SLUG = re.compile(r"[^a-z0-9_]+")
KINDS = {
    "threshold": (
        "A one-line check on values the analysers measured, such as levels.rms_dev_audio_hz >= 20. `pass` gives "
        "pass, an optional `warn` gives warn, anything else fails; a value that is missing makes it unrated."
    ),
    "python": (
        "A Python file in the project with check(keyup, run), for what one line cannot say: comparing key-ups, "
        "reading a file. It runs in the same isolated process as a project's own analyser."
    ),
}
# What an expression's first name can mean, besides `expr.ROOTS` (see `make_lookup`).
NAME_ROOTS = {
    "<analyser>": "An analyser's values for this key-up: a built-in's (listed in the catalog) or a project analyser's. "
    "Step into nested values with dots, such as fsk2.fields.seq, and into a list by number, such as fsk2.fields.0.",
    "<action>": "A results action's values: the action's `results.name`, then the value, such as radio.rssi_dbm. "
    "A run-scope test reads the run-level values.",
}
ERROR_STATUSES = {
    "error": "errored",
    "timeout": "timed out",
    "stale": "is out of date",
    "did_not_run": "did not run",
}


def manifest_tests(record: dict) -> list[dict]:
    snap = record.get("project_snapshot")
    manifest = snap.get("manifest") if isinstance(snap, dict) else None
    tests = manifest.get("tests") if isinstance(manifest, dict) else None
    return [t for t in tests if isinstance(t, dict) and isinstance(t.get("id"), str)] if isinstance(tests, list) else []


# -- applies --------------------------------------------------------------------------------------------------------


def _step_id(uid) -> str | None:
    return None if not isinstance(uid, str) else uid.split("#", 1)[0]


def applies(test: dict, row: dict, scope: str = "keyup") -> bool:
    """Whether `test` votes on this key-up. `row` has `tags`, `step` (a step uid or None) and `marker`. A test that does
    not apply casts no vote. `scope` is the scope the test works at ("keyup", or "run" for a run-scope Python test,
    which ignores the tag, step and marker conditions)."""
    rule = test.get("applies")
    if not isinstance(rule, dict):
        return True
    if rule.get("scope") not in (None, scope):
        return False
    if scope == "run":
        return True
    tags = row.get("tags") or {}
    if any(name not in tags or not _same(tags[name], value) for name, value in (rule.get("tags") or {}).items()):
        return False
    steps = rule.get("steps")
    if steps:
        uid = row.get("step")
        if not isinstance(uid, str) or not any(
            fnmatch.fnmatchcase(uid, p) or fnmatch.fnmatchcase(_step_id(uid) or "", p) for p in steps
        ):
            return False
    markers = rule.get("markers")
    return not markers or row.get("marker") in markers


# -- threshold tests ------------------------------------------------------------------------------------------------


def _walk(value, parts: tuple[str, ...]):
    for part in parts:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None, part
    return value, None


def make_lookup(row: dict, values: dict, failed: dict):
    """The lookup an expression sees for one key-up: `tags.x`, `input.x`, or `<analyser>.<value>`."""

    def lookup(parts: tuple[str, ...]):
        root, rest = parts[0], parts[1:]
        text = ".".join(parts)
        if root in ("tags", "input"):
            source = row.get(root) or {}
            if not rest:
                return expr.Missing(text, f"{root} has no value of its own; name one such as {root}.name")
            value, absent = _walk(source, rest)
            if absent is not None:
                why = "no tag of that name is set at this key-up" if root == "tags" else "nothing was typed for it"
                return expr.Missing(text, why)
            return value
        if root in values:
            if not rest:
                return expr.Missing(text, f"name a value of {root}, such as {root}.{next(iter(values[root]), 'value')}")
            value, absent = _walk(values[root], rest)
            if absent is not None:
                return expr.Missing(text, f"{root} has no value {absent!r} here")
            return value
        if root in failed:
            return expr.Missing(text, f"{root} {ERROR_STATUSES.get(failed[root], failed[root])}")
        return expr.Missing(text, f"{root} has no result for this key-up")

    return lookup


def _shown(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, str):
        return f'"{value[:40]}"'
    return "none" if value is None else str(value)[:40]


def _values_text(trees: list, lookup) -> str:
    seen: list[str] = []
    for tree in trees:
        for ref in expr.refs(tree):
            if ref not in seen:
                seen.append(ref)
    parts = []
    for ref in seen:
        value = lookup(tuple(ref.split(".")))
        parts.append(f"{ref} = {'missing' if isinstance(value, expr.Missing) else _shown(value)}")
    return ", ".join(parts)


def _is_run_scope(test: dict) -> bool:
    return isinstance(test.get("applies"), dict) and test["applies"].get("scope") == "run"


def _run_input(record: dict) -> dict:
    """What the owner typed for the run as a whole (`bind: run` input steps), the later answer winning."""
    values: dict = {}
    for entry in record.get("inputs") or []:
        if isinstance(entry, dict) and entry.get("bind") == "run" and isinstance(entry.get("values"), dict):
            values.update(entry["values"])
    return values


def run_threshold(test: dict, row: dict, values: dict, failed: dict | None = None) -> Vote:
    """The vote of one threshold test on one key-up. `values` is `{analyser: values}` of the analysers that gave an ok
    result; `failed` maps an analyser that did not to its status. A missing value is `unrated` with the reason."""
    vote = Vote(test["id"], "test", why=test.get("why") if isinstance(test.get("why"), str) else None)
    lookup = make_lookup(row, values, failed or {})
    try:
        pass_tree = expr.parse(test.get("pass"))
        warn_tree = expr.parse(test["warn"]) if test.get("warn") else None
    except expr.ExprError as error:
        vote.status, vote.reason = "error", f"The test's expression is not valid: {error}"
        return vote
    passed = expr.evaluate(pass_tree, lookup)
    warned = expr.evaluate(warn_tree, lookup) if warn_tree is not None else False
    trees = [pass_tree, *([warn_tree] if warn_tree is not None else [])]
    shown = _values_text(trees, lookup)
    vote.reads = sorted({ref.split(".")[0] for tree in trees for ref in expr.refs(tree)} - set(expr.ROOTS))
    if passed is True:
        vote.verdict, vote.reason = "pass", f"met {test['pass']}: {shown}"
    elif isinstance(passed, expr.Missing):  # it might have passed, so a met warn would be a guess
        vote.verdict, vote.reason = "unrated", str(passed)
    elif warned is True:
        vote.verdict, vote.reason = "warn", f"met only {test['warn']}, not {test['pass']}: {shown}"
    elif isinstance(warned, expr.Missing):
        vote.verdict, vote.reason = "unrated", str(warned)
    else:
        needed = test["warn"] if warn_tree is not None else test["pass"]
        vote.verdict, vote.reason = "fail", f"needs {needed}; got {shown}"
    return vote


# -- python tests ---------------------------------------------------------------------------------------------------


def read_python_test(project_dir: Path | None, test: dict) -> plugins.Block:
    """The Python test's file as a `plugins.Block` with entry `check`. Raises `plugins.PluginError` in plain words."""
    if project_dir is None:
        raise plugins.PluginError("The run has no project folder, so its Python tests cannot be found")
    relative = test.get("file")
    try:
        path = inside(project_dir, Path(str(relative)))
    except PathError as error:
        raise plugins.PluginError(f"{relative}: {error}") from None
    if not path.is_file() or path.is_symlink():
        raise plugins.PluginError(f"{relative} is not a file in the project any more")
    literals = plugins._literals(path.read_text(encoding="utf-8", errors="replace"))
    needs = literals.get("NEEDS", [])
    version = literals.get("VERSION")
    return plugins.Block(
        name="test_" + _SLUG.sub("_", str(test["id"]).lower()).strip("_")[:50],
        path=path,
        version=version if isinstance(version, str) else None,
        scope="run" if literals.get("SCOPE") == "run" else "keyup",
        needs=tuple(n for n in needs if isinstance(n, str)) if isinstance(needs, list | tuple) else (),
        lanes=(),
        sha256=plugins._sha256(path),
        timeout_s=PYTHON_TEST_TIMEOUT_S,
        entry="check",
    )


def _refs(found) -> list:
    return [int(ref) if isinstance(ref, str) and ref.isdigit() else ref for ref in found or []]


def _error_vote(test: dict, result: dict) -> Vote:
    return Vote(
        test["id"],
        "test",
        status="timeout" if result.get("status") == "timeout" else "error",
        reason=str(result.get("error") or "The test failed")[-600:],
    )


def _vote_from(test: dict, result: dict, needs=()) -> Vote:
    if result.get("status") != "ok":
        return _error_vote(test, result)
    found = result["verdict"]
    return Vote(
        test["id"],
        "test",
        verdict=found["status"],
        reason=found.get("reason", ""),
        refs=_refs(found.get("refs")),
        reads=list(needs),
    )


# -- the revision ---------------------------------------------------------------------------------------------------


def _keyup_inputs(rows: list[dict], results: dict[str, dict]) -> dict[int, tuple[dict, dict]]:
    """`{n: (values by analyser for ok results, status by analyser for the others)}`."""
    out: dict[int, tuple[dict, dict]] = {}
    for row in rows:
        values: dict = {}
        failed: dict = {}
        for name, found in results.items():
            result = found.get(str(row["n"]))
            if not isinstance(result, dict):
                continue
            if result.get("status", "ok") == "ok":
                values[name] = result.get("values") or {}
            else:
                failed[name] = result.get("status")
        out[row["n"]] = (values, failed)
    return out


def _analyser_votes(results: dict[str, dict], n: int) -> list[Vote]:
    """What the project's own analysers said about key-up `n` (their `verdict`), and which of them errored."""
    votes = []
    for name, found in results.items():
        result = found.get(str(n))
        if not isinstance(result, dict) or result.get("source") != "plugin":
            continue
        if result.get("status", "ok") != "ok":
            status = "timeout" if result.get("status") == "timeout" else "error"
            votes.append(Vote(name, "analyser", status=status, reason=str(result.get("error") or "It failed")[-600:]))
            continue
        found_verdict = result.get("verdict")
        if isinstance(found_verdict, dict):
            votes.append(
                Vote(
                    name,
                    "analyser",
                    verdict=found_verdict["status"],
                    reason=found_verdict.get("reason", ""),
                    refs=list(found_verdict.get("refs") or []),
                    reads=[name],
                )
            )
    return votes


def _builtin_errors(results: dict[str, dict], n: int) -> list[Vote]:
    """Built-in analysers that did not give an ok result for key-up `n`: errors, kept as votes with no verdict."""
    votes = []
    for name, found in results.items():
        result = found.get(str(n))
        if (
            isinstance(result, dict)
            and result.get("source") not in ("plugin", "action")  # an action's error is one vote on the run
            and result.get("status", "ok") != "ok"
        ):
            status = "timeout" if result.get("status") == "timeout" else "error"
            votes.append(Vote(name, "analyser", status=status, reason=str(result.get("error") or "It failed")[-600:]))
    return votes


def _counts(keyups: dict) -> dict:
    counts = {"pass": 0, "warn": 0, "fail": 0, "unrated": 0}
    for entry in keyups.values():
        verdict = entry.get("verdict")
        if isinstance(verdict, dict):
            counts[verdict["verdict"]] += 1
    return counts


def evaluate_revision(
    record: dict,
    rows: list[dict],
    results: dict[str, dict],
    *,
    rev: int,
    rev_dir: Path,
    run_dir: Path,
    project_dir: Path | None,
    provisional: bool = False,
    limits: plugins.Limits | None = None,
    context: dict | None = None,
    external: ExternalSet | None = None,
) -> dict:
    """Run every test of the run's project over `rows` and return the `tests.json` body.

    `rows` are the summary's key-up rows (`n, t0, t1, tags, step, marker, input, superseded`); `results` maps an
    analyser name to `{n: result}` (the revision's files, with the results actions' values among them). `external` is
    the revision's results actions: their own checks and verdicts vote on the run, and a run-scope threshold test
    reads their run-level values and the run's typed input. Superseded key-ups are left out: they get no vote and the
    run helpers do not see them."""
    limits = limits or plugins.Limits()
    tests = manifest_tests(record)
    live = [row for row in rows if not row.get("superseded")]
    data = _keyup_inputs(live, results)
    votes: dict[int, list[Vote]] = {row["n"]: [] for row in live}
    run_votes: list[Vote] = []
    skipped: list[dict] = []
    python: list[tuple[dict, plugins.Block]] = []
    run_values, run_failed = external.run_values() if external is not None else ({}, {})
    run_row = {"tags": {}, "input": _run_input(record)}
    run_votes.extend(external.votes() if external is not None else [])
    for test in tests:
        if test.get("kind") == "threshold" and _is_run_scope(test):
            if applies(test, run_row, "run"):
                run_votes.append(run_threshold(test, run_row, run_values, run_failed))
        elif test.get("kind") == "threshold":
            for row in live:
                if applies(test, row):
                    values, failed = data[row["n"]]
                    votes[row["n"]].append(run_threshold(test, row, values, failed))
        elif test.get("kind") == "python":
            if provisional:
                skipped.append({"id": test["id"], "why": "Python tests run when the recording has stopped"})
                continue
            try:
                python.append((test, read_python_test(project_dir, test)))
            except plugins.PluginError as error:
                failure = Vote(test["id"], "test", status="error", reason=str(error))
                if test.get("applies", {}).get("scope") == "run":
                    run_votes.append(failure)
                else:
                    for row in live:
                        if applies(test, row):
                            votes[row["n"]].append(replace(failure))
    if python:
        spec = {
            "keyups": [{**row, "values": data[row["n"]][0]} for row in sorted(live, key=lambda r: (r["t0"], r["n"]))],
            "marks": [m for m in record.get("marks", []) if isinstance(m, dict)],
            "steps": [s for s in record.get("steps", []) if isinstance(s, dict)],
            "inputs": [i for i in record.get("inputs", []) if isinstance(i, dict)],
            "tags_timeline": [t for t in record.get("tags_timeline", []) if isinstance(t, dict)],
        }
        for test, block in python:
            _run_python(test, block, live, spec, data, votes, run_votes, rev, rev_dir, run_dir, limits, context)
    keyups: dict[str, dict] = {}
    errors: list[dict] = []
    for row in live:
        n = row["n"]
        row_votes = [*votes[n], *_analyser_votes(results, n)]
        extra = _builtin_errors(results, n)
        entry_votes = [*row_votes, *extra]
        keyups[str(n)] = {"verdict": roll_up(row_votes), "votes": [vote.as_dict() for vote in entry_votes]}
        for vote in entry_votes:
            if vote.status != "ok":
                errors.append(
                    {"n": n, "source": vote.source, "kind": vote.kind, "status": vote.status, "reason": vote.reason}
                )
    for vote in run_votes:
        if vote.status != "ok":
            errors.append(
                {"n": None, "source": vote.source, "kind": vote.kind, "status": vote.status, "reason": vote.reason}
            )
    for row in rows:
        if row.get("superseded"):
            keyups[str(row["n"])] = {"verdict": None, "votes": [], "superseded": True}
    run = _run_verdict(keyups, run_votes)
    run["errors"] = {
        "analysers": sum(e["kind"] == "analyser" for e in errors),
        "tests": sum(e["kind"] == "test" for e in errors),
        "items": errors[:200],
    }
    return {
        "rev": rev,
        "provisional": provisional,
        "tests": [{"id": t["id"], "kind": t.get("kind")} for t in tests],
        "skipped": skipped,
        "keyups": keyups,
        "run": run,
    }


def _run_python(test, block, live, spec, data, votes, run_votes, rev, rev_dir, run_dir, limits, context) -> None:
    ctx = {"sample_rate": 0, "offset_hz": 0.0, "channel_hz": None, "bandwidth_hz": 12_500.0, "run_dir": str(run_dir)}
    if block.scope == "run":
        if not applies(test, {}, "run"):
            return
        targets: list[dict] = []
    else:
        targets = []
        for row in live:
            if not applies(test, row):
                continue
            values, failed = data[row["n"]]
            missing = [name for name in block.needs if name not in values]
            if missing:
                why = ERROR_STATUSES.get(failed.get(missing[0]), "has no result for this key-up")
                votes[row["n"]].append(
                    Vote(test["id"], "test", verdict="unrated", reason=f"needs {missing[0]}; {missing[0]} {why}")
                )
            else:
                targets.append({**row, "values": values})
        if not targets:
            return
    try:
        ran = plugins.run_plugin(
            block,
            run_dir,
            rev_dir,
            targets,
            ctx,
            block.timeout_s,
            limits,
            iq_path=run_dir / "iq.u8",
            total_samples=0,
            context={"rev": rev},
            check=spec,
        )
    except Exception as error:  # noqa: BLE001 - one test must never sink the others
        failure = Vote(test["id"], "test", status="error", reason=f"The test could not be run: {type(error).__name__}")
        (run_votes if block.scope == "run" else votes[targets[0]["n"]]).append(failure)
        return
    for key, result in ran["results"].items():
        vote = _vote_from(test, result, block.needs)
        if key == "run":
            run_votes.append(vote)
        elif int(key) in votes:
            votes[int(key)].append(vote)


def _run_verdict(keyups: dict, run_votes: list[Vote]) -> dict:
    """The computed run verdict: the worst key-up verdict or run-scope vote, with its source and key-up."""
    counts = _counts(keyups)
    best: dict | None = None
    for key, entry in keyups.items():
        found = entry.get("verdict")
        if not entry.get("votes") and run_votes:
            continue  # nothing applied to this key-up, and the run has votes of its own (run-scope tests, a tool's checks)
        if isinstance(found, dict) and (best is None or worse(found["verdict"], best["status"])):
            best = {**found, "status": found["verdict"], "keyup": int(key)}
    for found in (roll_up(run_votes),) if run_votes else ():
        if found["source"] is not None and (best is None or worse(found["verdict"], best["status"])):
            best = {**found, "status": found["verdict"], "keyup": None}
    if best is None or best["status"] == "unrated" and not any(counts[v] for v in RATED):
        reason = best["reason"] if best and best.get("reason") else "no tests apply"
        best = {"status": "unrated", "source": None, "reason": reason, "sources": [], "keyup": None}
    computed = {
        "status": best["status"],
        "source": best["source"],
        "reason": best["reason"],
        "keyup": best["keyup"],
        "sources": best["sources"],
        "refs": best.get("refs", []),
    }
    return {"computed": computed, "votes": [vote.as_dict() for vote in run_votes], "counts": counts}
