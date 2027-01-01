"""Resolve a Results draft against a pinned revision, without publishing or decoding anything."""

import json
import threading
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from workbench.analysis import revs, stream, worker
from workbench.analysis.builtins import LORA_MODES, intent, snapshot_analyser_settings
from workbench.analysis.detector_options import RunDetector
from workbench.analysis.keyup_edits import (
    CaptureGrid,
    Choice,
    DetectedIdentity,
    EditError,
    KeyupChange,
    KeyupEdits,
    ManualIdentity,
    ManualKeyup,
    SampleSpan,
    merge_keyups,
)
from workbench.store.paths import inside

Id = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Mode = Annotated[str, Field(min_length=1, max_length=64)]
Time = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Id
    new: bool = Field(False, strict=True)
    t0: Time
    t1: Time
    analyser: Mode | None = None


class PreviewChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    span: SampleSpan
    analyser: Mode | None


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_rev: StrictInt = Field(ge=1)
    draft_id: Id
    detector: RunDetector | None = None
    changes: tuple[KeyupChange, ...] = ()
    marks: tuple[Mark, ...] = ()
    remove: tuple[Id, ...] = ()
    detected: tuple[PreviewChoice, ...] = ()


def settings(record, saved):
    defaults = RunDetector.project(worker._options(snapshot_analyser_settings(record), "detector"))
    threshold = (record.get("analysis") or {}).get("threshold_db")
    current = saved.detector or defaults
    if threshold is not None:
        current = current.model_copy(update={"threshold_db": threshold})
    return defaults, current


def _unique(entries):
    items = list(entries)
    if len(items) != len(set(items)):
        raise EditError("Send only one change per key-up.")


def resolve(folder, record, summary, body: Draft, available):
    """Anchor choices before changing any bounds. Validate overlap against the final set of marks."""
    saved = KeyupEdits.from_record(record)
    defaults, current = settings(record, saved)
    iq, rate, offset, gaps = worker._capture(folder, record)
    grid = CaptureGrid(rate, tuple(stream.gap_free_segments(iq.stat().st_size // 2, rate, gaps)))
    _unique(change.number for change in body.changes)
    _unique([*body.remove, *(mark.id for mark in body.marks)])
    _unique(change.span for change in body.detected)
    for change in (*body.changes, *body.marks, *body.detected):
        if change.analyser is not None and change.analyser not in available:
            raise EditError("That analyser is not available for this key-up.")
    geometry = worker._saved_geometry(record, body.base_rev)
    rows = {row["n"]: row for row in summary["keyups"]}
    edits = saved
    for change in body.changes:
        row = rows.get(change.number)
        if row is None:
            raise EditError("This key-up is missing from the current results.")
        if row.get("analyse_as"):
            previous = Choice.model_validate(row["analyse_as"])
            if previous not in edits.choices:
                raise EditError("The saved choice changed. Open the latest results and try again.")
            identity = previous.identity
        elif row.get("manual"):
            identity = ManualIdentity(id=row["manual"])
        else:
            identity = DetectedIdentity(span=grid.span(worker._restore_keyup(grid, geometry, row)))
        edits = edits.choose(identity, change.analyser)
    for removed in body.remove:
        edits = edits.remove(ManualIdentity(id=removed))
    manual = {item.id: item for item in edits.manual}
    for mark in body.marks:
        if mark.new == (mark.id in manual):
            raise EditError("The marked key-up changed. Check the latest results.")
        manual[mark.id] = ManualKeyup(id=mark.id, span=grid.snap(mark.t0, mark.t1))
    options = body.detector or current
    # A threshold supplied to /analyse supersedes the saved setting for the pinned revision.
    override = options if body.detector or saved.detector else None
    edits = KeyupEdits(detector=override, manual=tuple(manual.values()), choices=edits.choices)
    for mark in body.marks:
        if "analyser" in mark.model_fields_set:
            edits = edits.choose(ManualIdentity(id=mark.id), mark.analyser)

    hot = _evidence(folder, body.base_rev, record, iq, offset, gaps, grid, current, options)
    keyups = stream.group_windows(hot, grid.segments, rate, **options.grouping())
    det = stream.Detection(rate, offset, options.threshold_db, 1, list(grid.segments), keyups)
    # Never equate row numbers across a split. The Inspector and preview must share a
    # single pending choice when the segment and both sample offsets are identical.
    originals = {}
    for row in rows.values():
        if not row.get("manual"):
            try:
                originals[grid.span(worker._restore_keyup(grid, geometry, row))] = row["n"]
            except EditError:
                # Old revisions can lack recoverable bounds. Use a fresh preview identity instead.
                continue
    merged = merge_keyups(det, edits)
    if body.detected:
        numbers = {identity: n for n, identity in merged.identities.items()}
        for change in body.detected:
            if originals.get(change.span) in {item.number for item in body.changes}:
                raise EditError("Send only one choice for this key-up.")
            identity = DetectedIdentity(span=change.span)
            number = numbers.get(identity)
            if number is None:
                raise EditError("A preview key-up changed. Undo its analyser choice and choose again.")
            former = merged.choices.get(number)
            if former:
                edits = edits.choose(former.identity, None)
            edits = edits.choose(identity, change.analyser)
        merged = merge_keyups(det, edits)
    preview = []
    for keyup in merged.detection.keyups:
        identity = merged.identities[keyup.n]
        choice = merged.choices.get(keyup.n)
        preview.append(
            {
                "t0": round(keyup.t0, 3),
                "t1": round(keyup.t1, 3),
                "analyser": choice.analyser if choice else None,
                **(
                    {"manual": identity.id}
                    if isinstance(identity, ManualIdentity)
                    else {"span": identity.span.model_dump(), "base_number": originals.get(identity.span)}
                ),
            }
        )
    return edits, {
        "keyups": preview,
        "notices": merged.notices,
        "seconds": grid.segments[-1][1] / rate,
        "defaults": defaults.model_dump(),
        "current": current.model_dump(),
    }


# Cold previews (old revisions, changing the threshold, or leaving whole-capture mode)
# need one IQ pass. Serialise those reads and retain just the packed flags for recent settings.
_reader = threading.Lock()


@lru_cache(maxsize=3)
def _scan(iq, stamp, rate, offset, gap_json, bws, threshold):
    det = stream.detect(iq, rate, offset, gaps=json.loads(gap_json), wide_bws=bws, threshold_db=threshold)
    return b"".join(np.packbits(segment).tobytes() for segment in det.hot)


def _evidence(folder, rev, record, iq, offset, gaps, grid, current, options):
    win = stream.window_raw(grid.sample_rate)
    counts = [(stop - start) // win for start, stop in grid.segments]
    if options.whole_capture:
        return [np.zeros(count, dtype=bool) for count in counts]
    packed = None
    if not current.whole_capture and current.threshold_db == options.threshold_db:
        path = inside(revs.rev_dir(folder, rev), Path("hot.bin"))
        if path.is_file():
            packed = path.read_bytes()
    if packed is None:
        modes = snapshot_analyser_settings(record)
        bws = ()
        if any(intent(name, modes) != "off" for name in LORA_MODES):
            _, _, levels = worker._project_settings(record)
            bws = tuple(worker._more_options(modes, levels)["lora"]["bws"])
        info = iq.stat()
        with _reader:
            packed = _scan(
                iq,
                (info.st_mtime_ns, info.st_size),
                grid.sample_rate,
                offset,
                json.dumps(gaps),
                bws,
                options.threshold_db,
            )
    if len(packed) != sum((count + 7) // 8 for count in counts):
        raise EditError("Capture length changed. Re-analyse the run first.")
    result = []
    start = 0
    for count in counts:
        size = (count + 7) // 8
        result.append(np.unpackbits(np.frombuffer(packed, np.uint8, size, start), count=count).view(bool))
        start += size
    return result
