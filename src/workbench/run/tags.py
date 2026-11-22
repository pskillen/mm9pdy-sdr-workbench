"""Tags in force during a run, kept as a timeline so any moment can be asked "what applied then?".

`tags_timeline` is a list of `{t, wall, tags, source}`: `tags` is the full set in force from `t` (seconds on the
capture clock) and `source` is the step uid or `marker:<key>` that changed it. A change made before recording began
has `t: null` and counts from the start of the capture.
"""

from __future__ import annotations


def tags_at(timeline: list[dict] | tuple[dict, ...], t: float | None) -> dict:
    """The tags in force at capture time `t`. `None` asks for the latest set."""
    found: dict = {}
    for entry in timeline:
        when = entry.get("t")
        if t is not None and when is not None and when > t:
            break
        found = entry["tags"]
    return dict(found)


class TagState:
    """The current tags plus the timeline that explains them."""

    def __init__(self, timeline: list[dict] | None = None):
        self.timeline: list[dict] = list(timeline or [])

    @property
    def current(self) -> dict:
        return dict(self.timeline[-1]["tags"]) if self.timeline else {}

    def apply(self, changes: dict, t: float | None, wall: float, source: str) -> dict:
        entry = {"t": t, "wall": wall, "tags": {**self.current, **changes}, "source": source}
        self.timeline.append(entry)
        return entry
