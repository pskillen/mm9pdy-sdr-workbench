"""The draft of one `screen-log` field: the photographed screens a step has so far, and the log text they make.

A draft belongs to one (step instance, field). It is plain data with no I/O beyond `load` and `save`: the run engine
holds the lock, writes the photo files and publishes. Rows are merged from the readings of every shot (by badge when
the preset has numbered rows, by overlap of whole lines when it has not); the owner's edits win over any reading.
See docs/features/screen-logs/README.md.
"""

from __future__ import annotations

import json
from contextlib import suppress
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

from workbench.store.runs import write_json

if TYPE_CHECKING:
    from workbench.project.schema import ScreenPreset

MAX_SHOTS = 40  # per field per attempt
MAX_NUMBER = 999  # shot ids are s01 ... s999 and are never reused inside a draft
TEXT_LIMIT = 8000  # characters of merged or plain text (the same as a typed answer)
ROW_LIMIT = 200  # characters of one edited row
READING = "reading"


class DraftError(ValueError):
    """A change the draft cannot take. The message is in plain words; `status` is the HTTP code."""

    def __init__(self, message: str, status: int = 409, *, row: dict | None = None):
        super().__init__(message)
        self.status = status
        self.row = row


@dataclass
class Shot:
    id: str
    n: int
    client_id: str
    at: str
    device: str
    frame: tuple[int, int]
    screen_box: tuple[float, float, float, float]
    zoom: str
    bytes: int
    state: str = "none"  # reading | read | failed | none
    reader: str | None = None
    error: str | None = None
    rows: list[dict] = field(default_factory=list)  # [{badge, text, doubt, cut}]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "n": self.n,
            "client_id": self.client_id,
            "at": self.at,
            "device": self.device,
            "frame": list(self.frame),
            "screen_box": list(self.screen_box),
            "zoom": self.zoom,
            "bytes": self.bytes,
            "state": self.state,
            "reader": self.reader,
            "error": self.error,
            "rows": [dict(row) for row in self.rows],
        }

    @classmethod
    def from_dict(cls, body: dict) -> Shot:
        return cls(
            id=body["id"],
            n=body["n"],
            client_id=body["client_id"],
            at=body.get("at", ""),
            device=body.get("device", ""),
            frame=(int(body["frame"][0]), int(body["frame"][1])),
            screen_box=tuple(float(item) for item in body["screen_box"]),  # type: ignore[arg-type]
            zoom=body.get("zoom", ""),
            bytes=int(body.get("bytes", 0)),
            state=body.get("state", "none"),
            reader=body.get("reader"),
            error=body.get("error"),
            rows=[dict(row) for row in body.get("rows") or []],
        )


@dataclass
class Draft:
    uid: str
    field: str
    screen: str  # the preset reference the field names
    state: str = "open"  # open | submitted | abandoned
    reason: str | None = None
    rev: int = 0  # grows on every change, readings included: a submit or Clear that saw an older one is refused
    next_n: int = 1
    shots: list[Shot] = field(default_factory=list)
    edits: dict[int, dict] = field(default_factory=dict)  # badge -> {"text": str | None, "rev": int}
    plain: str | None = None
    plain_rev: int = 0

    # -- changes --

    def _changed(self) -> None:
        self.rev += 1

    def shot(self, shot_id: str) -> Shot | None:
        return next((item for item in self.shots if item.id == shot_id), None)

    def by_client(self, client_id: str) -> Shot | None:
        return next((item for item in self.shots if item.client_id == client_id), None)

    def add_shot(self, client_id: str, at: str, device: str, frame, screen_box, zoom: str, nbytes: int) -> Shot:
        if len(self.shots) >= MAX_SHOTS:
            raise DraftError(f"That is {MAX_SHOTS} screens: submit or clear first")
        if self.next_n > MAX_NUMBER:
            raise DraftError("This step has had too many screens: clear it first")
        n = self.next_n
        self.next_n += 1
        found = Shot(f"s{n:02d}", n, client_id, at, device, tuple(frame), tuple(screen_box), zoom, nbytes)
        self.shots.append(found)
        self._changed()
        return found

    def drop_last(self) -> Shot:
        if not self.shots:
            raise DraftError("There is no screen to undo")
        gone = self.shots.pop()
        self._changed()
        return gone

    def clear(self, rev: int) -> list[Shot]:
        if rev != self.rev:
            raise DraftError("A new screen arrived; check it first")
        gone, self.shots = self.shots, []
        self.edits, self.plain = {}, None
        self.plain_rev += 1
        self._changed()
        return gone

    def set_reading(self, shot_id: str, rows: list[dict] | None, reader: str | None, error: str | None) -> bool:
        """A reader's answer for one shot: its rows, or why it failed. False when the shot is gone."""
        found = self.shot(shot_id)
        if found is None:
            return False
        if rows is None:
            found.state, found.error, found.rows = "failed", error or "Not read", []
        else:
            found.state, found.error, found.rows = "read", None, [dict(row) for row in rows]
        found.reader = reader
        self._changed()
        return True

    def mark(self, shot_id: str, state: str, error: str | None = None) -> None:
        found = self.shot(shot_id)
        if found is not None:
            found.state, found.error = state, error
            if state == READING:
                found.rows, found.reader = [], None
            self._changed()

    def row_rev(self, badge: int) -> int:
        return self.edits.get(badge, {}).get("rev", 0)

    def edit_row(self, badge: int, text: str, rev: int, preset: ScreenPreset) -> None:
        if not has_badges(preset):
            raise DraftError("This screen has no row numbers: edit the whole text instead", 400)
        if type(badge) is not int or not 1 <= badge <= MAX_NUMBER:
            raise DraftError("Give the row number", 400)
        text = " ".join(str(text).split())
        if len(text) > ROW_LIMIT:
            raise DraftError(f"Keep a row to {ROW_LIMIT} characters", 400)
        if rev != self.row_rev(badge):
            current = next((row for row in merge(self, preset)[0] if row["badge"] == badge), None)
            raise DraftError("Changed on another device", row=current or {"badge": badge, "text": "", "rev": rev})
        self.edits[badge] = {"text": text or None, "rev": rev + 1}  # an empty text takes the edit back
        self._changed()

    def set_row_drop(self, badge: int, dropped: bool, rev: int, preset: ScreenPreset) -> None:
        if not has_badges(preset):
            raise DraftError("This screen has no row numbers: edit the whole text instead", 400)
        if type(badge) is not int or not 1 <= badge <= MAX_NUMBER:
            raise DraftError("Give the row number", 400)
        if rev != self.row_rev(badge):
            current = next((row for row in merge(self, preset)[0] if row["badge"] == badge), None)
            raise DraftError("Changed on another device", row=current or {"badge": badge, "text": "", "rev": rev})
        if dropped:
            kept = self.edits.get(badge, {}).get("text") or None
            self.edits[badge] = {"text": "", "dropped": True, "kept": kept, "rev": rev + 1}
        elif badge in self.edits and self.edits[badge].get("dropped"):
            kept = self.edits[badge].get("kept")
            if kept:
                self.edits[badge] = {"text": kept, "rev": rev + 1}
            else:
                del self.edits[badge]
        else:
            raise DraftError("That row is not dropped", 400)
        self._changed()

    def set_plain(self, text: str, rev: int) -> None:
        if rev != self.plain_rev:
            raise DraftError("Changed on another device")
        text = "\n".join(line.rstrip() for line in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        text = text.strip()
        if len(text) > TEXT_LIMIT:
            raise DraftError(f"Keep the text to {TEXT_LIMIT} characters", 400)
        self.plain = text or None  # empty text goes back to the rows
        self.plain_rev += 1
        self._changed()

    def close(self, state: str, reason: str | None = None) -> None:
        """The step finished with this draft (`submitted`) or left it behind (`abandoned`). Photos stay."""
        if self.state == "open":
            self.state, self.reason = state, reason
            for found in self.shots:
                if found.state == READING:  # the step is over: nobody is waiting for the answer
                    found.state, found.error = "none", None

    def abandon(self, reason: str) -> None:
        self.close("abandoned", reason)

    # -- storage --

    def to_dict(self) -> dict:
        return {
            "uid": self.uid,
            "field": self.field,
            "screen": self.screen,
            "state": self.state,
            "reason": self.reason,
            "rev": self.rev,
            "next_n": self.next_n,
            "shots": [item.to_dict() for item in self.shots],
            "edits": {str(badge): dict(item) for badge, item in self.edits.items()},
            "plain": self.plain,
            "plain_rev": self.plain_rev,
        }

    @classmethod
    def from_dict(cls, body: dict) -> Draft:
        return cls(
            uid=body["uid"],
            field=body["field"],
            screen=body.get("screen", ""),
            state=body.get("state", "open"),
            reason=body.get("reason"),
            rev=int(body.get("rev", 0)),
            next_n=int(body.get("next_n", 1)),
            shots=[Shot.from_dict(item) for item in body.get("shots") or []],
            edits={int(badge): dict(item) for badge, item in (body.get("edits") or {}).items()},
            plain=body.get("plain"),
            plain_rev=int(body.get("plain_rev", 0)),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, self.to_dict())

    @classmethod
    def load(cls, path: Path) -> Draft:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def summary(self) -> dict:
        """What the run's input entry keeps of a submitted draft."""
        return {
            "shots": [item.id for item in self.shots],
            "screen": self.screen,
            "readers": sorted({item.reader for item in self.shots if item.reader}),
            "edited_rows": sum(1 for item in self.edits.values() if item["text"]),
            "plain": self.plain is not None,
        }


# -- the merge --


def has_badges(preset: ScreenPreset) -> bool:
    return preset.rows is not None and preset.rows.badge is not None


def merge(draft: Draft, preset: ScreenPreset) -> tuple[list[dict], list[list[int]], str]:
    """The rows, the gaps between row numbers, and the text of a draft. Plain text, when set, is the text."""
    rows = _by_badge(draft, preset) if has_badges(preset) else _by_overlap(draft, preset)
    gaps: list[list[int]] = []
    if has_badges(preset):
        numbers = [row["badge"] for row in rows]
        gaps = [[a + 1, b - 1] for a, b in pairwise(numbers) if b > a + 1]
    if draft.plain is not None:
        return rows, gaps, draft.plain
    lines = [f"{row['badge']} {row['text']}" if row["badge"] is not None else row["text"] for row in rows]
    return rows, gaps, "\n".join(lines)


def _max_chars(preset: ScreenPreset) -> int | None:
    return preset.rows.max_chars if preset.rows is not None else None


def _by_badge(draft: Draft, preset: ScreenPreset) -> list[dict]:
    limit = _max_chars(preset)
    found: dict[int, list[dict]] = {}  # badge -> one reading per distinct text, in the order first seen
    for shot in draft.shots:
        for row in shot.rows:
            badge = row.get("badge")
            if type(badge) is not int:
                continue
            seen = found.setdefault(badge, [])
            same = next((item for item in seen if item["text"] == row["text"]), None)
            if same is None:
                seen.append({"text": row["text"], "doubt": list(row.get("doubt") or []), "cut": bool(row.get("cut"))})
                same = seen[-1]
                same["from"] = []
            if shot.id not in same["from"]:
                same["from"].append(shot.id)
    rows = []
    extra = {b for b, item in draft.edits.items() if item.get("text") and not item.get("dropped")}
    for badge in sorted(set(found) | extra):
        readings = found.get(badge, [])
        edit = draft.edits.get(badge)
        if edit is not None and edit.get("dropped"):
            continue
        seen_in = []
        for item in readings:
            seen_in.extend(shot_id for shot_id in item["from"] if shot_id not in seen_in)
        seen_in.sort()
        if edit is not None and edit["text"]:
            rows.append(
                {
                    "badge": badge,
                    "text": edit["text"],
                    "doubt": [],
                    "cut": False,
                    "seen": seen_in,
                    "choices": None,
                    "edited": True,
                    "rev": edit["rev"],
                }
            )
            continue
        first = readings[0]
        rows.append(
            {
                "badge": badge,
                "text": first["text"],
                "doubt": first["doubt"],
                "cut": first["cut"] or (limit is not None and len(first["text"]) >= limit),
                "seen": seen_in,
                "choices": [{"text": item["text"], "from": list(item["from"])} for item in readings]
                if len(readings) > 1
                else None,
                "edited": False,
                "rev": edit["rev"] if edit is not None else 0,
            }
        )
    return rows


def _by_overlap(draft: Draft, preset: ScreenPreset) -> list[dict]:
    """No row numbers: each shot's lines join the log after the longest run of whole lines that ends the log so far
    and starts the shot; with no such run they are simply added."""
    limit = _max_chars(preset)
    log: list[dict] = []
    for shot in draft.shots:
        lines = shot.rows
        most = min(len(log), len(lines))
        skip = next(
            (k for k in range(most, 0, -1) if [r["text"] for r in log[-k:]] == [r["text"] for r in lines[:k]]), 0
        )
        for kept in log[len(log) - skip :]:
            kept["seen"].append(shot.id)
        for row in lines[skip:]:
            log.append(
                {
                    "badge": None,
                    "text": row["text"],
                    "doubt": list(row.get("doubt") or []),
                    "cut": bool(row.get("cut")) or (limit is not None and len(row["text"]) >= limit),
                    "seen": [shot.id],
                    "choices": None,
                    "edited": False,
                    "rev": 0,
                }
            )
    return log


def abandon_open(inputs: Path) -> list[dict]:
    """Close every open `draft.json` under a run's `inputs/` folder: the workbench that held them has gone. A shot that
    was waiting to be read is marked failed. Returns the `screen_drafts` records of the drafts it closed."""
    closed = []
    if inputs.is_symlink() or not inputs.is_dir():
        return closed
    for part in inputs.glob("*/*/.upload-*.part"):
        with suppress(OSError):
            part.unlink()
    for path in sorted(inputs.glob("*/*/draft.json")):
        try:
            draft = Draft.load(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if draft.state != "open" or path.is_symlink():
            continue
        for item in draft.shots:
            if item.state == READING:
                item.state, item.error = "failed", "Not read: the workbench restarted"
        draft.abandon("the workbench stopped")
        try:
            draft.save(path)
        except OSError:
            continue
        if draft.shots:
            closed.append(
                {
                    "step_uid": draft.uid,
                    "field": draft.field,
                    "state": draft.state,
                    "shots": [item.id for item in draft.shots],
                    "reason": draft.reason,
                }
            )
    return closed
