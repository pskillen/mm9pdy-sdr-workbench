"""Plain helpers over the timeline keys of a `run.json` dict. No imports from the rest of the workbench, so the
run store, the analysis worker and the engine can all use them."""

from __future__ import annotations

from datetime import UTC, datetime

# How close two key-up start times must be to count as the same key-up (a revision may round differently).
SAME_KEYUP_S = 0.05


def interrupt_steps(record: dict, reason: str, wall: float | None = None) -> None:
    """A run that stopped being driven (the workbench stopped or died): its active step becomes `aborted`."""
    steps = record.get("steps")
    if not isinstance(steps, list):
        return
    wall = datetime.now(UTC).timestamp() if wall is None else wall
    for step in steps:
        if isinstance(step, dict) and step.get("status") == "active":
            step.update(status="aborted", wall_end=wall, reason=reason)


def in_span(spans: list[dict], t: float) -> bool:
    return any(
        isinstance(s.get("t_from"), int | float)
        and isinstance(s.get("t_to"), int | float)
        and s["t_from"] <= t < s["t_to"]
        for s in spans
    )


def is_restored(restored: list, t0: float) -> bool:
    return any(isinstance(r, int | float) and abs(r - t0) <= SAME_KEYUP_S for r in restored)


def restore(record: dict, t0: float) -> bool:
    """Un-mark the superseded key-up that started at `t0`. False when no superseded span covers it."""
    spans = record.get("superseded") if isinstance(record.get("superseded"), list) else []
    if not in_span(spans, t0):
        return False
    restored = record.setdefault("restored", [])
    if not is_restored(restored, t0):
        restored.append(t0)
    return True
