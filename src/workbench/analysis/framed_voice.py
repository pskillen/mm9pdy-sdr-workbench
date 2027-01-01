"""Per-transmission voice records and coverage on the capture clock."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

from workbench import decoders
from workbench.analysis import voice_hook
from workbench.store.wav import write_wav

if TYPE_CHECKING:
    from workbench.analysis.keyup_audio import KeyAudio
    from workbench.analysis.transmissions import TransmissionCandidate

_RATE = decoders.WAV_RATE
FRAME_S = decoders.FRAME_SAMPLES / _RATE
_STATES = ("unavailable", "non_voice", "lost", "decoded")


def over_frames_dir(folder: Path, n: int) -> Path:
    return folder / "transmissions" / f"k{n:02d}"


TIMELINE_MODES = ("dmr", "dpmr", "m17", "nxdn", "p25", "ysf")


def listen_name(n: int) -> str:
    return f"k{n:02d}-listen.wav"


class ListenTimeline:
    """Place decoded blocks on the analysed span's 8 kHz sample clock."""

    def __init__(self, analysed_s: float):
        self.pcm = np.zeros(round(analysed_s * _RATE), dtype="<i2")
        self.playable = False

    def place(self, pcm: np.ndarray, width: int, slots: Iterable[tuple[float, bool]]) -> None:
        for block, (at, received) in zip(pcm.reshape(-1, width), slots, strict=True):
            if not received:
                continue
            first = round(at * _RATE)
            lo, hi = max(0, first), min(len(self.pcm), first + width)
            if lo < hi:
                self.pcm[lo:hi] = block[lo - first : hi - first]
                self.playable = True

    def place_records(self, over: VoiceOver, pcm: np.ndarray) -> None:
        self.place(
            pcm,
            decoders.FRAME_SAMPLES,
            ((over.voice_start + offset, kind == "received") for offset, kind in over.voice["records"]),
        )

    def write(self, voice_map: dict, folder: Path, n: int) -> None:
        if self.playable:
            folder.mkdir(parents=True, exist_ok=True)
            name = listen_name(n)
            write_wav(folder / name, self.pcm, _RATE)
            voice_map.update(
                voice_timeline_file=f"{folder.name}/{name}",
                voice_timeline_t0_s=voice_map["analysed_t0_s"],
                voice_timeline_s=len(self.pcm) / _RATE,
            )


class _TransmissionSource(Protocol):
    @property
    def candidate(self) -> TransmissionCandidate | None: ...


@dataclass
class VoiceOver:
    acquisition: _TransmissionSource
    voice: dict | None = None
    reason: str | None = None
    note: str | None = None
    payload_offset_s: float = 0.0
    signalling: list[tuple[float, float]] = field(default_factory=list)
    rf_bounds: tuple[float, float] | None = None
    frame_s: float = FRAME_S

    @property
    def voice_start(self) -> float | None:
        return self.voice["t0"] + self.payload_offset_s if self.voice else None

    @property
    def first_voiced(self) -> float | None:
        if self.voice is not None:
            return self.voice_start + next(offset for offset, kind in self.voice["records"] if kind == "received")
        return None

    def bounds(self, rate: int) -> tuple[float, float] | None:
        candidate = self.acquisition.candidate
        return (candidate.start / rate, candidate.stop / rate) if candidate is not None else self.rf_bounds


def _coverage(over: VoiceOver, start: float, stop: float, origin: float, decoded: bool) -> list[dict]:
    first, last = round(start * _RATE), round(stop * _RATE)
    coverage = np.zeros(last - first, dtype=np.uint8)

    def paint(lo, hi, state):
        lo = max(first, round(lo * _RATE))
        hi = min(last, round(hi * _RATE))
        if lo < hi:
            coverage[lo - first : hi - first] = state

    for lo, hi in over.signalling:
        paint(lo, hi, 1)
    if over.voice:
        for offset, kind in over.voice["records"]:
            at = over.voice_start + offset
            state = {"non_voice": 1, "lost": 2, "received": 3 if decoded else 0}[kind]
            paint(at, at + over.frame_s, state)
    cuts = [0, *(np.flatnonzero(np.diff(coverage)) + 1), len(coverage)]
    return [
        {
            "t0_s": origin + (start if lo == 0 else (first + lo) / _RATE),
            "t1_s": origin + (stop if hi == len(coverage) else (first + hi) / _RATE),
            "state": _STATES[coverage[lo]],
        }
        for lo, hi in pairwise(cuts)
        if lo < hi
    ]


def analyse_voice(
    mode,
    audio: KeyAudio,
    analysed_s: float,
    acquired: list[_TransmissionSource],
    primary: _TransmissionSource,
    *,
    describe,
    write_frames,
    n,
    frames_dir,
    voice_dir,
    decoder,
    capped,
    max_analysed_s,
    count_key,
) -> tuple[dict, dict, list[str]]:
    """Write the primary legacy files and process each extractable over once."""
    origin = audio.t0 + audio.a0 / audio.rate
    voice_map = new_map(origin, analysed_s)
    timeline = ListenTimeline(analysed_s) if voice_dir is not None and n and decoder else None
    primary_values, primary_notes = {}, []
    overs = _reconcile(describe, acquired, audio.rate)
    for index, (over, (start, stop)) in enumerate(overs, 1):
        acquisition = over.acquisition
        is_primary = acquisition is primary
        ident = f"over-{index:02d}"
        start, stop = max(0.0, start), min(analysed_s, stop)
        if stop <= start:
            continue
        values, notes = {}, []
        reason = over.reason
        if over.voice is not None:
            # Fusion reuses two existing owner-configured decoders, selected per over.
            codec = over.voice["decoder_mode"] if mode == "ysf" else mode
            setting = (decoder or {}).get(codec) if mode == "ysf" else decoder
            frames_file = None
            if frames_dir is not None and n:
                folder = over_frames_dir(frames_dir, n) / ident
                write_frames(over.voice, n, folder, acquisition)
                frames_file = folder / f"{n}.frames"
                if is_primary:
                    write_frames(over.voice, n, frames_dir, acquisition)
                    frames_file = frames_dir / f"{n}.frames"
            if reason:
                if frames_file is not None:
                    if over.note:
                        notes.append(over.note)
                    if setting:
                        values.update(voice_decoded=False, voice_reason=reason)
            elif not setting:
                reason = f"No {decoders.MODES.get(codec, {}).get('label', codec.upper())} voice decoder is configured."
            elif frames_file is None:
                reason = "The voice frames file was not written."
            else:
                values, voice_notes = voice_hook.decode(
                    codec,
                    setting,
                    frames_file,
                    n,
                    voice_dir if is_primary else None,
                    capped,
                    voice_t0_s=origin + over.voice_start,
                    max_analysed_s=max_analysed_s,
                    on_pcm=None if timeline is None else partial(timeline.place_records, over),
                )
                notes.extend(voice_notes)
                reason = values.get("voice_reason")
        elif over.note:
            notes.append(over.note)
        if is_primary:
            if over.voice is not None:
                values[count_key] = over.voice["frames"]
            primary_values, primary_notes = values, notes
        voice_map["transmissions"].append(
            transmission(over, ident, start, stop, origin, reason, bool(values.get("voice_decoded")))
        )
    if timeline is not None:
        timeline.write(voice_map, voice_dir, n)
    return voice_map, primary_values, primary_notes


def new_map(origin: float, analysed_s: float) -> dict:
    return {"analysed_t0_s": origin, "analysed_t1_s": origin + analysed_s, "transmissions": []}


def transmission(over, ident, start, stop, origin, reason, decoded):
    first_voiced = over.first_voiced
    records = over.voice["records"] if over.voice else []
    return {
        "id": ident,
        "t0_s": origin + start,
        "t1_s": origin + stop,
        "voice_t0_s": origin + first_voiced if first_voiced is not None else None,
        "frames": sum(kind == "received" for _, kind in records),
        "frames_missing": sum(kind == "lost" for _, kind in records),
        "reason": reason,
        "runs": _coverage(over, start, stop, origin, decoded),
    }


def voice_coverage(audio, analysed_s, acquired, describe):
    """Describe candidates even when no voice decode can run."""
    origin = audio.t0 + audio.a0 / audio.rate
    result = new_map(origin, analysed_s)
    for i, (over, (start, stop)) in enumerate(_reconcile(describe, acquired, audio.rate), 1):
        start, stop = max(0.0, start), min(analysed_s, stop)
        if stop > start:
            result["transmissions"].append(transmission(over, f"over-{i:02d}", start, stop, origin, over.reason, False))
    return result


def _reconcile(describe, acquired, rate):
    """A recovered span supersedes overlapping misses. Keep disjoint missed candidates in time order."""
    bounded = []
    recovered = []
    for acquisition in acquired:
        over = describe(acquisition)
        if (bounds := over.bounds(rate)) is not None:
            bounded.append((over, bounds))
            if acquisition.candidate is None:
                recovered.append(bounds)
    if recovered:
        bounded = [
            (over, (start, stop))
            for over, (start, stop) in bounded
            if over.acquisition.candidate is None or all(stop <= first or start >= last for first, last in recovered)
        ]
    return sorted(bounded, key=lambda entry: entry[1])
