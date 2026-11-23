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
    """The current tags plus the timeline that explains them.

    Entries are kept in time order. A marker's tags can reach the engine a moment after a later step already set
    some, so `apply` inserts by `t` and rebuilds the full sets that follow, each entry's own changes applied in order.
    """

    def __init__(self, timeline: list[dict] | None = None):
        self.timeline: list[dict] = list(timeline or [])
        previous: dict = {}
        self._changes: list[dict] = []
        for entry in self.timeline:
            self._changes.append({k: v for k, v in entry["tags"].items() if previous.get(k) != v})
            previous = entry["tags"]

    @property
    def current(self) -> dict:
        return dict(self.timeline[-1]["tags"]) if self.timeline else {}

    def apply(self, changes: dict, t: float | None, wall: float, source: str) -> dict:
        entry = {"t": t, "wall": wall, "tags": {}, "source": source}
        position = len(self.timeline)
        # An entry with no time (before recording) stays first; a timed one goes after every entry at or before it.
        while position > 0 and t is not None:
            before = self.timeline[position - 1]["t"]
            if before is None or before <= t:
                break
            position -= 1
        self.timeline.insert(position, entry)
        self._changes.insert(position, dict(changes))
        running: dict = {}
        for item, delta in zip(self.timeline, self._changes, strict=True):
            running = {**running, **delta}
            item["tags"] = dict(running)
        return entry
