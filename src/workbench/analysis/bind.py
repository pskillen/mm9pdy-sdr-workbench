"""Bind a final key-up to what the run knew when it started: the tags in force, the step that was active, the nearest
marker before it, whether a redo set it aside, and the typed input that belongs to it.

Everything comes from the timeline keys of `run.json` (see docs/reference/run-folder.md). A free run has none of
them, so its key-ups get empty tags, no step and no input; the marker still binds. Times are on the capture clock,
the same clock key-up times use, so numbering differences between a live key-up and a final one never matter: an
input names a *time*, and the final key-up that covers that time takes it.
"""

from __future__ import annotations

from workbench.run import record as keys
from workbench.run.tags import tags_at
from workbench.store.export import nearest_marker


def _list(record: dict, name: str) -> list:
    found = record.get(name)
    return found if isinstance(found, list) else []


def bind_keyup(record: dict, t0: float, t1: float) -> dict:
    """`{tags, step, marker, superseded, input}` for a key-up that ran from `t0` to `t1` seconds."""
    timeline = [entry for entry in _list(record, "tags_timeline") if isinstance(entry, dict) and "tags" in entry]
    step = None
    for item in _list(record, "steps"):
        start = item.get("t_start") if isinstance(item, dict) else None
        if isinstance(start, int | float) and start <= t0:
            step = item.get("uid")
    marks = [m for m in _list(record, "marks") if isinstance(m, dict) and m.get("label")]
    spans = [s for s in _list(record, "superseded") if isinstance(s, dict)]
    superseded = keys.in_span(spans, t0) and not keys.is_restored(_list(record, "restored"), t0)
    values: dict = {}
    for entry in _list(record, "inputs"):
        when = entry.get("t") if isinstance(entry, dict) else None
        if entry.get("bind") == "keyup" and isinstance(when, int | float) and t0 <= when <= t1:
            values.update(entry.get("values") or {})
    return {
        "tags": tags_at(timeline, t0),
        "step": step,
        "marker": nearest_marker(marks, t0),
        "superseded": superseded,
        "input": values,
    }


def bandwidth_hz(tags: dict) -> float | None:
    """The `bandwidth` tag as a channel width in hertz, or None when it is missing or not a positive number."""
    value = tags.get("bandwidth")
    if isinstance(value, bool) or not isinstance(value, int | float) or not value > 0:
        return None
    return float(value)
