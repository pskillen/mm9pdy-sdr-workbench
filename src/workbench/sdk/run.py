"""The `run` object a project's Python test is handed: `def check(keyup, run)`. See docs/reference/python-tests.md.

A test judges one key-up (`SCOPE = "keyup"`) or the whole run (`SCOPE = "run"`, called once with `keyup=None`) and can
look at the other key-ups of the run through these helpers. Superseded key-ups (set aside by a redo) are invisible to
every helper, and every key-up a test sees has `values` holding each analyser's output as `{name: {...}}`.

```python
from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["fsk2"]
SCOPE = "keyup"


def check(keyup, run):
    prev = run.previous(keyup, tags={"radio": keyup.tags["radio"]}, decoded="fsk2")
    if prev is None:
        return verdict("unrated", "first decoded send from this radio")
    return verdict("pass", "there is an earlier send", refs=[prev.n])
```
"""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence

from workbench.sdk.types import Keyup


def _same(have, want) -> bool:
    if isinstance(have, bool) or isinstance(want, bool):
        return have is want
    if isinstance(have, int | float) and isinstance(want, int | float):
        return have == want
    return str(have) == str(want)


def _matches(keyup: Keyup, tags: dict | None) -> bool:
    return all(name in keyup.tags and _same(keyup.tags[name], value) for name, value in (tags or {}).items())


def keyup_from_record(record: dict) -> Keyup:
    """A `Keyup` (without its samples) from a stored key-up row; `values` is `{analyser: values}`."""
    return Keyup(
        n=int(record["n"]),
        t0=float(record["t0"]),
        t1=float(record["t1"]),
        tags=dict(record.get("tags") or {}),
        step=record.get("step"),
        marker=record.get("marker"),
        input=dict(record.get("input") or {}),
        values=dict(record.get("values") or {}),
        core=(0, 0),
        audio_core=(0, 0),
        needs=(),
    )


class Run:
    """The run as a test sees it. Build one with `Run.from_record(...)`; the workbench does, you never need to."""

    def __init__(
        self,
        keyups: Sequence[Keyup],
        marks: Sequence[dict] = (),
        steps: Sequence[dict] = (),
        inputs: Sequence[dict] = (),
        tags_timeline: Sequence[dict] = (),
    ):
        self._keyups = sorted(keyups, key=lambda k: (k.t0, k.n))
        self._marks = [m for m in marks if isinstance(m.get("t"), int | float) and m.get("label")]
        self._steps = [s for s in steps if isinstance(s.get("t_start"), int | float)]
        self._timeline = list(tags_timeline)
        self.input: dict = {}
        for entry in inputs:
            if entry.get("bind") == "run":
                self.input.update(entry.get("values") or {})

    def keyups(self, tags: dict | None = None) -> list[Keyup]:
        """Every key-up of the run in time order, or only those whose tags include all of `tags`."""
        return [k for k in self._keyups if _matches(k, tags)]

    def previous(self, keyup: Keyup, tags: dict | None = None, decoded: str | None = None) -> Keyup | None:
        """The latest key-up before `keyup` whose tags include `tags`. With `decoded="fsk2"` it must also have a
        good decode from that analyser: its `crc_ok` is true or, when that analyser has no `crc_ok`, it has a result
        at all. None when there is no such key-up."""
        for candidate in reversed(self._keyups):
            if candidate.t0 >= keyup.t0 or candidate.n == keyup.n or not _matches(candidate, tags):
                continue
            if decoded is not None:
                found = candidate.values.get(decoded)
                if not isinstance(found, dict):
                    continue
                if "crc_ok" in found and found["crc_ok"] is not True:
                    continue
            return candidate
        return None

    def between(self, a: Keyup, b: Keyup, marker: str | None = None, step: str | None = None) -> bool:
        """Whether a marker labelled `marker` was pressed, or a step whose id matches the glob `step` began, after
        `a` ended and before `b` began (either order of `a` and `b` works). With neither given it is False."""
        lo, hi = sorted((a, b), key=lambda k: k.t0)
        start, stop = lo.t1, hi.t0
        if marker is not None and any(
            start <= m["t"] <= stop and fnmatch.fnmatchcase(str(m["label"]), marker) for m in self._marks
        ):
            return True
        return step is not None and any(
            start <= s["t_start"] <= stop and fnmatch.fnmatchcase(str(s.get("step_id")), step) for s in self._steps
        )

    def tags_at(self, t: float | None) -> dict:
        """The tags in force at capture time `t` (None: the latest set)."""
        found: dict = {}
        for entry in self._timeline:
            when = entry.get("t")
            if t is not None and when is not None and when > t:
                break
            found = entry.get("tags") or {}
        return dict(found)

    @classmethod
    def from_record(cls, spec: dict) -> Run:
        """From the stored shape: `{keyups: [rows], marks, steps, inputs, tags_timeline}`."""
        return cls(
            [keyup_from_record(row) for row in spec.get("keyups", [])],
            spec.get("marks", []),
            spec.get("steps", []),
            spec.get("inputs", []),
            spec.get("tags_timeline", []),
        )
