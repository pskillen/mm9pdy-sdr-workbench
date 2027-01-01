"""Persistent run edits and their mapping onto a capture's window grid."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, TypeAdapter, ValidationError, model_validator

from workbench.analysis.detector_options import RunDetector
from workbench.analysis.stream import WINDOW_S, Detection, KeyUp, window_keyup, window_raw


class EditError(ValueError):
    """An edit cannot be applied to this capture."""


class _Stored(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SampleSpan(_Stored):
    """Half-open offsets in the compact IQ file, on one segment's window grid."""

    segment: StrictInt = Field(ge=0)
    start: StrictInt = Field(ge=0)
    stop: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def positive(self) -> SampleSpan:
        if self.start >= self.stop:
            raise ValueError("A key-up needs at least one window.")
        return self

    def overlap(self, other: SampleSpan) -> int:
        if self.segment != other.segment:
            return 0
        return max(0, min(self.stop, other.stop) - max(self.start, other.start))


class ManualIdentity(_Stored):
    kind: Literal["manual"] = "manual"
    id: StrictStr = Field(min_length=1)


class DetectedIdentity(_Stored):
    kind: Literal["detected"] = "detected"
    span: SampleSpan


Identity = Annotated[ManualIdentity | DetectedIdentity, Field(discriminator="kind")]


class ManualKeyup(_Stored):
    id: StrictStr = Field(min_length=1)
    span: SampleSpan

    @property
    def identity(self) -> ManualIdentity:
        return ManualIdentity(id=self.id)


class Choice(_Stored):
    identity: Identity
    analyser: StrictStr = Field(min_length=1)


class KeyupEdits(_Stored):
    version: Literal[1] = 1
    detector: RunDetector | None = None
    manual: tuple[ManualKeyup, ...] = ()
    choices: tuple[Choice, ...] = ()

    @model_validator(mode="after")
    def consistent(self) -> KeyupEdits:
        ids = {item.id for item in self.manual}
        if len(ids) != len(self.manual):
            raise ValueError("Manual key-up IDs must be unique.")
        by_time = sorted(self.manual, key=lambda item: (item.span.segment, item.span.start))
        if any(left.span.overlap(right.span) for left, right in pairwise(by_time)):
            raise ValueError("Manual key-ups overlap.")
        identities = {choice.identity for choice in self.choices}
        if len(identities) != len(self.choices):
            raise ValueError("A key-up can have only one analyser choice.")
        if any(isinstance(identity, ManualIdentity) and identity.id not in ids for identity in identities):
            raise ValueError("An analyser choice refers to a missing manual key-up.")
        return self

    @classmethod
    def from_record(cls, record: dict) -> KeyupEdits:
        if "keyup_edits" not in record:
            return cls()
        block = record["keyup_edits"]
        version = block.get("version") if isinstance(block, dict) else None
        if type(version) is not int or version != 1:
            raise EditError("This run uses an unsupported key-up edits format.")
        try:
            return cls.model_validate(block)
        except ValidationError as error:
            raise EditError("This run's saved key-up edits are invalid.") from error

    def write_to(self, record: dict) -> None:
        """Update the record within the same RunStore.modify call as revision publication."""
        if self.manual or self.choices or self.detector:
            record["keyup_edits"] = self.model_dump(mode="json")
        else:
            record.pop("keyup_edits", None)

    def choose(self, identity: Identity, analyser: str | None) -> KeyupEdits:
        choices = tuple(choice for choice in self.choices if choice.identity != identity)
        if analyser is not None:
            choices += (Choice(identity=identity, analyser=analyser),)
        return KeyupEdits(detector=self.detector, manual=self.manual, choices=choices)

    def mark(
        self,
        grid: CaptureGrid,
        t0: float,
        t1: float,
        *,
        manual_id: str | None = None,
    ) -> tuple[KeyupEdits, ManualKeyup]:
        if manual_id is not None and all(item.id != manual_id for item in self.manual):
            raise EditError("This manual key-up no longer exists.")
        span = grid.snap(t0, t1)
        if any(span.overlap(item.span) for item in self.manual if item.id != manual_id):
            raise EditError("The marked span overlaps a manual key-up.")
        saved = ManualKeyup(id=manual_id if manual_id is not None else uuid4().hex, span=span)
        manual = (
            (*self.manual, saved)
            if manual_id is None
            else tuple(saved if item.id == manual_id else item for item in self.manual)
        )
        return KeyupEdits(detector=self.detector, manual=manual, choices=self.choices), saved

    def remove(self, identity: ManualIdentity) -> KeyupEdits:
        manual = tuple(item for item in self.manual if item.id != identity.id)
        if len(manual) == len(self.manual):
            raise EditError("This manual key-up no longer exists.")
        choices = tuple(choice for choice in self.choices if choice.identity != identity)
        return KeyupEdits(detector=self.detector, manual=manual, choices=choices)


class KeyupChange(_Stored):
    number: StrictInt = Field(ge=1)
    analyser: Annotated[StrictStr, Field(min_length=1, max_length=64)] | None


class KeyupChoiceJob(_Stored):
    kind: Literal["choice"] = "choice"
    base_rev: StrictInt = Field(ge=1)
    changes: tuple[KeyupChange, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_numbers(self) -> KeyupChoiceJob:
        if len({change.number for change in self.changes}) != len(self.changes):
            raise ValueError("Send one choice per key-up.")
        return self


class ManualEditsJob(_Stored):
    kind: Literal["manual"] = "manual"
    base_rev: StrictInt = Field(ge=1)
    edits: KeyupEdits
    draft_id: str | None = None


KeyupEditJob = Annotated[KeyupChoiceJob | ManualEditsJob, Field(discriminator="kind")]
EDIT_JOB = TypeAdapter(KeyupEditJob)


@dataclass(frozen=True)
class CaptureGrid:
    sample_rate: int
    segments: tuple[tuple[int, int], ...]

    @classmethod
    def from_detection(cls, det: Detection) -> CaptureGrid:
        return cls(det.sample_rate, tuple(det.segments))

    def span(self, keyup: KeyUp) -> SampleSpan:
        start, _ = self.segments[keyup.segment]
        win = window_raw(self.sample_rate)
        return SampleSpan(segment=keyup.segment, start=start + keyup.w0 * win, stop=start + keyup.w1 * win)

    def keyup(self, n: int, span: SampleSpan) -> KeyUp:
        if span.segment >= len(self.segments):
            raise EditError("The saved key-up is outside its recorder segment.")
        start, stop = self.segments[span.segment]
        if not start <= span.start < span.stop <= stop:
            raise EditError("The saved key-up is outside its recorder segment.")
        win = window_raw(self.sample_rate)
        w0, remainder0 = divmod(span.start - start, win)
        w1, remainder1 = divmod(span.stop - start, win)
        if remainder0 or remainder1:
            raise EditError("The saved key-up does not match the capture's window grid.")
        return window_keyup(n, span.segment, w0, w1, self.segments, self.sample_rate)

    def snap(self, t0: float, t1: float) -> SampleSpan:
        rate = self.sample_rate
        if not (math.isfinite(t0) and math.isfinite(t1) and 0 <= t0 < t1):
            raise EditError("Choose a start and an end in capture time.")
        if not self.segments or t1 > self.segments[-1][1] / rate:
            raise EditError("The marked span is outside the capture.")
        win = window_raw(rate)
        for segment, (start, stop) in enumerate(self.segments):
            if start / rate <= t0 < t1 <= stop / rate:
                first = round((t0 - start / rate) / WINDOW_S)
                last = round((t1 - start / rate) / WINDOW_S)
                if first >= last or start + last * win > stop:
                    raise EditError("The marked span must cover whole 10 ms windows within the recorder segment.")
                return SampleSpan(segment=segment, start=start + first * win, stop=start + last * win)
        raise EditError("The marked span crosses a recorder gap.")

    def legacy_keyup(self, n: int, t0: float, t1: float) -> KeyUp:
        """Recover an old summary row only if its millisecond-rounded bounds match one window span."""
        error = "Re-analyse this run to recover the key-up's original bounds."
        if (
            not self.segments
            or type(t0) not in (int, float)
            or type(t1) not in (int, float)
            or not 0 <= t0 < t1 <= round(self.segments[-1][1] / self.sample_rate, 3)
        ):
            raise EditError(error)
        matches = []
        win = window_raw(self.sample_rate)
        for segment, (start, stop) in enumerate(self.segments):
            base = start / self.sample_rate
            w0 = round((t0 - base) / WINDOW_S)
            w1 = round((t1 - base) / WINDOW_S)
            if 0 <= w0 < w1 <= (stop - start) // win:
                keyup = window_keyup(n, segment, w0, w1, self.segments, self.sample_rate)
                if (round(keyup.t0, 3), round(keyup.t1, 3)) == (t0, t1):
                    matches.append(keyup)
        if len(matches) != 1:
            raise EditError(error)
        return matches[0]


@dataclass(frozen=True)
class MergedKeyups:
    detection: Detection
    identities: dict[int, Identity]
    choices: dict[int, Choice]
    notices: tuple[str, ...]


def _bind_detected(
    choices: tuple[Choice, ...],
    anchors: dict[DetectedIdentity, int],
) -> dict[int, Choice]:
    """Use exact anchors first, then only unique mutual-overlap matches in both directions."""
    matched = {
        anchors[choice.identity]: choice
        for choice in choices
        if isinstance(choice.identity, DetectedIdentity) and choice.identity in anchors
    }
    exact_choices = set(matched.values())
    candidates: dict[Choice, list[int]] = {}
    counts: dict[int, int] = {}
    for choice in choices:
        if choice in exact_choices or not isinstance(choice.identity, DetectedIdentity):
            continue
        span = choice.identity.span
        candidates[choice] = []
        for anchor, number in anchors.items():
            if number in matched:
                continue
            other = anchor.span
            common = span.overlap(other)
            # A majority of both spans excludes incidental overlap and exact half splits.
            if 2 * common > max(span.stop - span.start, other.stop - other.start):
                candidates[choice].append(number)
                counts[number] = counts.get(number, 0) + 1
    for choice, numbers in candidates.items():
        if len(numbers) == 1 and counts[numbers[0]] == 1:
            matched[numbers[0]] = choice
    return matched


def merge_keyups(det: Detection, edits: KeyupEdits) -> MergedKeyups:
    """Merge saved spans after detection, retaining the detector's original numbers."""
    grid = CaptureGrid.from_detection(det)
    anchors = {keyup.n: DetectedIdentity(span=grid.span(keyup)) for keyup in det.keyups}
    if not edits.manual and not edits.choices:
        return MergedKeyups(det, anchors, {}, ())
    choices = _bind_detected(edits.choices, {anchor: number for number, anchor in anchors.items()})
    by_identity = {choice.identity: choice for choice in edits.choices}
    next_n = max(anchors, default=0) + 1
    manual = {next_n + i: item for i, item in enumerate(edits.manual)}
    identities: dict[int, Identity] = {number: item.identity for number, item in manual.items()}
    rows = [grid.keyup(number, item.span) for number, item in manual.items()]
    notices = []
    for keyup in det.keyups:
        anchor = anchors[keyup.n]
        conflicts = [number for number, item in manual.items() if anchor.span.overlap(item.span)]
        if conflicts:
            numbers = ", ".join(f"#{number}" for number in conflicts)
            notices.append(
                f"Automatic key-up #{keyup.n} overlaps manual key-up {numbers}. "
                "Remove the overlapping manual spans to restore automatic detection on the next analysis."
            )
        else:
            identities[keyup.n] = anchor
            rows.append(keyup)
    applied = {n: choice for n, choice in choices.items() if n in identities}
    applied.update(
        (number, by_identity[identity])
        for number, identity in identities.items()
        if isinstance(identity, ManualIdentity) and identity in by_identity
    )
    applied_choices = set(applied.values())
    for choice in edits.choices:
        if choice not in applied_choices and isinstance(choice.identity, DetectedIdentity):
            time = choice.identity.span.start / grid.sample_rate
            notices.append(f"The choice to analyse as {choice.analyser} at {time:.3f} s could not be matched.")
    return MergedKeyups(
        replace(det, keyups=sorted(rows, key=lambda keyup: keyup.t0)), identities, applied, tuple(notices)
    )
