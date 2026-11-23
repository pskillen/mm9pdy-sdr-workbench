"""The results table: one row per combination of the project's `group_by` tags, written as `rev-N/table.json`.

`build_table(record, summary, tests, results_table, results)` is a pure function of one revision's files and the
run's `run.json`, so a tests-only revision (an input typed, a key-up restored) recomputes it without re-analysing.
See docs/features/timelines/results-table.md.

Columns: `sent` (the `expect.keyups` of the done prompt steps whose tags at their start match the row), `on_air`
(key-ups in the row that are not superseded), `decoded` (those with an FSK CRC ok), `verdict` (the worst key-up
verdict in the row; run-scope votes are not part of it) and `{id, label, count}` columns that count the row's key-ups
for which an expression holds (a missing ref does not count).
"""

from __future__ import annotations

from workbench.analysis import tests_eval
from workbench.project import expr
from workbench.run.tags import tags_at

BUILTIN_LABELS = {"sent": "Sent", "on_air": "On air", "decoded": "Decoded", "verdict": "Verdict"}
MISSING = "—"
_ORDER = ("pass", "unrated", "warn", "fail")  # worst last, as `verdicts.roll_up` ranks them


def _manifest(record: dict) -> dict:
    snap = record.get("project_snapshot")
    manifest = snap.get("manifest") if isinstance(snap, dict) else None
    return manifest if isinstance(manifest, dict) else {}


def table_config(record: dict, rows: list[dict]) -> dict:
    """The manifest's `results_table`, or the default: every declared tag any key-up carries, in declared order, with
    `sent`, `on_air`, `decoded` and `verdict`."""
    manifest = _manifest(record)
    found = manifest.get("results_table")
    if isinstance(found, dict) and isinstance(found.get("group_by"), list):
        return found
    declared = [name for name in (manifest.get("tags") or {}) if isinstance(name, str)]
    seen = {name for row in rows for name in (row.get("tags") or {})}
    group = [name for name in declared if name in seen] + sorted(seen - set(declared))
    return {"group_by": group, "columns": ["sent", "on_air", "decoded", "verdict"]}


def _worst(counts: dict) -> str:
    for status in reversed(_ORDER):
        if counts.get(status):
            return status
    return "unrated"


def _key(tags: dict, group_by: list[str]) -> tuple:
    return tuple(tags[name] if name in tags and tags[name] is not None else MISSING for name in group_by)


def _sent(record: dict, group_by: list[str]) -> list[tuple[float, tuple, int]]:
    """`(t_start, key, expected key-ups)` of each done prompt step that expects any."""
    timeline = [e for e in record.get("tags_timeline") or [] if isinstance(e, dict) and "tags" in e]
    found = []
    for step in record.get("steps") or []:
        if not isinstance(step, dict) or step.get("block") != "prompt" or step.get("status") != "done":
            continue
        start = step.get("t_start")
        expect = step.get("expect")
        count = expect.get("keyups") if isinstance(expect, dict) else None
        if isinstance(start, int | float) and type(count) is int and count > 0:
            found.append((float(start), _key(tags_at(timeline, start), group_by), count))
    return found


def _columns(config: dict) -> list[dict]:
    columns = []
    for item in config.get("columns") or []:
        if isinstance(item, str):
            columns.append({"id": item, "label": BUILTIN_LABELS.get(item, item), "builtin": True})
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            column = {"id": item["id"], "label": item.get("label") or item["id"], "builtin": False}
            try:
                column["tree"] = expr.parse(item.get("count"))
            except expr.ExprError as error:
                column["error"] = f"The count expression is not valid: {error}"
            columns.append(column)
    return columns


def build_table(
    record: dict,
    summary: dict,
    tests: dict,
    results_table: dict | None = None,
    results: dict[str, dict] | None = None,
) -> dict:
    """`{timeline, group_by, columns: [{id, label}], rows: [{key, cells, keyups, verdict, counts}], totals}`.

    `timeline` is true for a run that walked a timeline (the page opens it on the By tag tab).

    `key` maps each group-by tag to the row's value (`—` where a key-up has no such tag). Rows come in the order each
    combination first appears (its first key-up or its first done step). `results` is `{analyser: {n: result}}`, so
    a count expression can read analyser values (`fsk2.crc_ok == true`); without it only `tags` and `input` resolve."""
    rows = [row for row in summary.get("keyups") or [] if isinstance(row, dict)]
    config = results_table if isinstance(results_table, dict) else table_config(record, rows)
    group_by = [name for name in config.get("group_by") or [] if isinstance(name, str)]
    columns = _columns(config)
    live = [row for row in rows if not row.get("superseded")]
    inputs = tests_eval._keyup_inputs(live, results or {})
    judged = (tests or {}).get("keyups") or {}
    custom = [column for column in columns if not column["builtin"]]
    groups: dict[tuple, dict] = {}

    def group(key: tuple, when: float) -> dict:
        found = groups.get(key)
        if found is None:
            found = groups[key] = {
                "key": dict(zip(group_by, key, strict=True)),
                "first": when,
                "sent": 0,
                "keyups": [],
                "decoded": 0,
                "counted": {column["id"]: 0 for column in custom},
                "counts": {status: 0 for status in _ORDER},
            }
        else:
            found["first"] = min(found["first"], when)
        return found

    for when, key, count in _sent(record, group_by):
        group(key, when)["sent"] += count
    for row in live:
        found = group(_key(row.get("tags") or {}, group_by), float(row.get("t0") or 0.0))
        found["keyups"].append(row["n"])
        if (row.get("decode") or {}).get("crc_ok") is True:
            found["decoded"] += 1
        verdict = ((judged.get(str(row["n"])) or {}).get("verdict") or {}).get("verdict")
        found["counts"][verdict if verdict in _ORDER else "unrated"] += 1
        values, failed = inputs[row["n"]]
        lookup = tests_eval.make_lookup(row, values, failed)
        for column in custom:
            if "tree" in column and expr.evaluate(column["tree"], lookup) is True:
                found["counted"][column["id"]] += 1

    out_rows = []
    totals = {"sent": 0, "on_air": 0, "decoded": 0, **{column["id"]: 0 for column in custom}}
    total_counts = {status: 0 for status in _ORDER}
    for found in sorted(groups.values(), key=lambda g: g["first"]):
        cells = {"sent": found["sent"], "on_air": len(found["keyups"]), "decoded": found["decoded"], **found["counted"]}
        verdict = _worst(found["counts"]) if found["keyups"] else "unrated"
        cells["verdict"] = verdict
        for name in totals:
            totals[name] += cells[name]
        for status, count in found["counts"].items():
            total_counts[status] += count
        out_rows.append(
            {
                "key": found["key"],
                "cells": cells,
                "keyups": found["keyups"],
                "verdict": verdict,
                "counts": found["counts"],
            }
        )
    totals["verdict"] = _worst(total_counts) if live else "unrated"
    return {
        "rev": summary.get("rev"),
        "timeline": any(isinstance(step, dict) for step in record.get("steps") or []),
        "group_by": group_by,
        "columns": [
            {k: v for k, v in {"id": c["id"], "label": c["label"], "error": c.get("error")}.items() if v is not None}
            for c in columns
        ],
        "rows": out_rows,
        "totals": {"cells": totals, "keyups": [n for r in out_rows for n in r["keyups"]], "counts": total_counts},
    }
