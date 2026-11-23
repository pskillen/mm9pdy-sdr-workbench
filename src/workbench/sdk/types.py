"""The objects a project's analyser is handed: `Keyup`, `Capture` and `Context`.

These are the public contract. An analyser file defines `VERSION`, optionally `SCOPE`, `NEEDS` and `LANES`, and
`analyse(keyup, ctx)` (key-up scope) or `analyse(capture, ctx)` (capture scope). See
docs/reference/analyser-contract.md for the whole thing.

Memory: nothing here reads a whole capture. `Keyup.iq` and `Keyup.audio` are built the first time they are used, from a
`np.memmap` slice of the capture file covering the key-up and 200 ms either side, and are dropped when the next key-up
starts. The process also has an address-space limit (2 GiB by default), so stream a long capture with `iq_chunks`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np

AUDIO_RATE = 48_000
IQ_MAX_SAMPLES = 8_000_000  # `Keyup.iq` is refused above this (about 32 s at 240 kS/s); use `iq_chunks`
_CHUNK_MAX = 4_000_000


class SdkError(RuntimeError):
    """A plain-words problem with how an analyser used the SDK (it becomes that key-up's error)."""


@dataclass(frozen=True)
class Context:
    """What the run and the project say, the same for every key-up of one job."""

    sample_rate: int  # S/s of the capture file
    audio_rate: int  # 48000, the rate of `Keyup.audio`
    channel_hz: float | None  # the radio channel the run was tuned to
    bandwidth_hz: float  # channel width: the frequency's `bandwidth_hz`, or the `bandwidth` tag when a key-up has one
    offset_hz: float  # the dongle's tuning offset (the channel sits this far above the tuned centre in the file)
    options: dict  # `analysers.<name>.options` from project.json
    run_dir: Path  # the run's folder (read only by convention; the capture is `run_dir / "iq.u8"`)
    project_dir: Path | None  # the project's folder, or None for the built-in default project
    out_dir: Path  # where an image goes: write `out_dir / "eye.png"` and list it under `images`
    references: dict[str, Path] = field(default_factory=dict)  # `analysers.<name>.references`: name -> checked path

    def reference(self, name: str) -> Path:
        """The project file named `name` under `analysers.<analyser>.references` in project.json. The workbench has
        already checked that it is a plain file inside the project folder. Raises SdkError when it is not declared."""
        try:
            return self.references[name]
        except KeyError:
            known = ", ".join(sorted(self.references)) or "none"
            raise SdkError(
                f"No reference named {name!r} (declared: {known}). Add it to analysers.<name>.references"
            ) from None


@dataclass
class Keyup:
    """One detected transmission."""

    n: int  # 1-based, the number the page shows
    t0: float  # capture time of the start, seconds
    t1: float  # and of the end
    tags: dict  # empty until timelines exist
    step: str | None  # the timeline step it belongs to, or None
    marker: str | None  # the marker pressed during it, or None
    input: dict  # the answers to the step's questions; empty until timelines exist
    values: dict  # the built-ins' values for this key-up: {"levels": {...}, "fsk2": {...}, ...}
    core: tuple[int, int]  # (start, stop) indices into `iq` of the detected span, context excluded
    audio_core: tuple[int, int]  # the same span as indices into `audio`
    needs: tuple[str, ...] = ("iq",)
    _iq_u8: Callable[[], np.ndarray] | None = field(default=None, repr=False)
    _iq: Callable[[], np.ndarray] | None = field(default=None, repr=False)
    _chunks: Callable[[float], Iterator[np.ndarray]] | None = field(default=None, repr=False)
    _audio: Callable[[], np.ndarray] | None = field(default=None, repr=False)
    _cache: dict = field(default_factory=dict, repr=False)

    def _need(self, what: str) -> None:
        if what not in self.needs:
            raise SdkError(f"Add NEEDS = [{what!r}] to the analyser to use keyup.{what}")

    @property
    def iq(self) -> np.ndarray:
        """complex64 IQ at the capture's full sample rate with the channel shifted to DC, the key-up plus 200 ms
        either side (clipped at the capture's start, end and any recorder gap). Needs `NEEDS` to include "iq". A very
        long key-up is refused (SdkError): use `iq_chunks` for those."""
        self._need("iq")
        if "iq" not in self._cache:
            self._cache["iq"] = self._iq()  # type: ignore[misc]
        return self._cache["iq"]

    @property
    def iq_u8(self) -> np.ndarray:
        """The raw capture bytes of the same span as a read-only `np.memmap` of interleaved uint8 I, Q (centre 127.5,
        channel NOT shifted to DC). Only the span is mapped, never the whole file."""
        self._need("iq")
        return self._iq_u8()  # type: ignore[misc]

    def iq_chunks(self, seconds: float = 1.0) -> Iterator[np.ndarray]:
        """The span of `iq` as complex64 chunks of about `seconds` each (at most 4 M samples), with the channel at DC
        and the phase continuous across chunks. Use this for a key-up too long for `iq`."""
        self._need("iq")
        if not isinstance(seconds, int | float) or seconds <= 0:
            raise SdkError("iq_chunks(seconds) needs a positive number of seconds")
        return self._chunks(float(seconds))  # type: ignore[misc]

    @property
    def audio(self) -> np.ndarray:
        """float32 instantaneous frequency in hertz at 48 kHz (`ctx.audio_rate`): the key-up plus 200 ms either side
        through a 15 kHz low-pass and `resample_poly`, then the phase difference of successive samples. It is the
        demodulation the built-ins use, so the numbers agree with theirs. Needs `NEEDS` to include "audio". The
        channel's own offset is NOT removed (see `keyup.values['levels']['offset_hz']`)."""
        self._need("audio")
        if "audio" not in self._cache:
            self._cache["audio"] = self._audio()  # type: ignore[misc]
        return self._cache["audio"]

    @cached_property
    def duration(self) -> float:
        return self.t1 - self.t0

    def free(self) -> None:
        """Drop the arrays built so far (the harness calls this between key-ups)."""
        self._cache.clear()


@dataclass
class Capture:
    """The whole capture, for an analyser with `SCOPE = "capture"`. Stream `iq_path` yourself (or use `iq_slice` and
    `iq_chunks`); nothing is loaded for you."""

    keyups: list[dict]  # [{n, t0, t1, length_s, tags, step, marker, values, ...}], the detected key-ups in order
    iq_path: Path  # the capture file: interleaved uint8 I, Q
    total_samples: int
    sample_rate: int
    offset_hz: float
    values: dict = field(default_factory=dict)  # the built-ins' capture-level values (the detector's)
    _chunks: Callable[[float], Iterator[np.ndarray]] | None = field(default=None, repr=False)
    _slice: Callable[[int, int], np.ndarray] | None = field(default=None, repr=False)

    def iq_slice(self, start: int, stop: int) -> np.ndarray:
        """complex64 samples [start, stop) with the channel at DC. Keep `stop - start` modest: it is all in memory."""
        if not 0 <= start <= stop <= self.total_samples:
            raise SdkError(f"iq_slice({start}, {stop}) is outside the capture's {self.total_samples} samples")
        if stop - start > IQ_MAX_SAMPLES:
            raise SdkError(f"iq_slice is limited to {IQ_MAX_SAMPLES} samples at a time; use iq_chunks")
        return self._slice(start, stop)  # type: ignore[misc]

    def iq_chunks(self, seconds: float = 1.0) -> Iterator[np.ndarray]:
        """The whole capture as complex64 chunks of about `seconds` each, channel at DC, phase continuous."""
        if not isinstance(seconds, int | float) or seconds <= 0:
            raise SdkError("iq_chunks(seconds) needs a positive number of seconds")
        return self._chunks(float(seconds))  # type: ignore[misc]


def chunk_samples(seconds: float, rate: int) -> int:
    return max(1, min(_CHUNK_MAX, int(seconds * rate)))
