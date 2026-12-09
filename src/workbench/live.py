from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from struct import Struct
from threading import Event, Lock, Thread
from typing import Protocol

import numpy as np

from workbench.dsp.core import level_dbfs, live_row
from workbench.live_detect import KeyupDetector

_COLUMNS = 140
_FFT_SAMPLES = 4096
_MIN_HZ, _MAX_HZ = -25_000.0, 25_000.0
# kind u8, seq u32, t f32, snr i16, power i16, then 140 bins: 153 bytes.
_FRAME = Struct(f"<BIfhh{_COLUMNS}s")
# After the recorder exits, catch up at most this many hops (2 s) before finalizing.
_CATCH_UP_HOPS = 100


class LiveHub(Protocol):
    def reset_waterfall(self, run: str | None = None) -> None: ...
    def publish_binary(self, data: bytes) -> None: ...
    def publish(self, kind: str, payload: dict) -> None: ...
    def publish_state(self, part: str, value: dict) -> None: ...


def pack_wf(seq: int, t: float, snr_db: float, power_db: float, row: bytes) -> bytes:
    def centidb(db: float) -> int:
        return max(-32768, min(32767, round(db * 100)))

    if len(row) != _COLUMNS:
        raise ValueError(f"A waterfall row needs {_COLUMNS} columns")
    return _FRAME.pack(1, seq, t, centidb(snr_db), centidb(power_db), row)


class LiveTail:
    """Read a growing capture on its sample clock and publish live measurements."""

    def __init__(
        self,
        path: Path,
        sample_rate: int,
        offset_hz: float,
        hub: LiveHub,
        detector: KeyupDetector,
        marks_provider: Callable[[], list[dict]],
        context_provider: Callable[[float], dict] | None = None,
    ):
        self.path = path
        self.sample_rate = sample_rate
        self.offset_hz = offset_hz
        self.hub = hub
        self.detector = detector
        self.marks_provider = marks_provider
        self.context_provider = context_provider
        self._stop = Event()
        self._lock = Lock()
        self._thread = Thread(target=self._run, name="live-tail", daemon=True)
        self._started = False
        self._final_samples: int | None = None
        self._keyups: list[dict] = []
        self._open = False  # the detector's `open`, set only after a key-up that closed it is in `_keyups`
        self._seq = 0
        self._display_floor = None
        self._noise_floor = None
        self._peak_snr = None

    def start(self, run: str | None = None) -> None:
        self.hub.reset_waterfall(run)
        self.hub.publish_state("onair", {"on": False, "t": 0.0})
        self._publish_live(None, None, _MIN_HZ, _MAX_HZ, None)
        self._started = True
        self._thread.start()

    def stop(self, final_bytes: int | None = None) -> None:
        """Finish the run. `final_bytes` freezes the capture size once its writer has exited."""
        if final_bytes is not None:
            self._final_samples = final_bytes // 2
        self._stop.set()
        if self._started:
            self._thread.join()

    def keyups(self) -> list[dict]:
        with self._lock:
            return deepcopy(self._keyups)

    def keyed(self) -> bool:
        """A key-up is open: on air, or ended and not yet published. False once the tail has stopped.

        Read after `keyups()`-based counts would race a closing key-up, so callers read this first: it turns False
        only once that key-up is in `keyups()`, never between the detector's writes."""
        with self._lock:
            return self._started and not self._stop.is_set() and self._open

    def _read_window(self, start: int, end: int) -> bytes | None:
        nbytes = (end - start) * 2
        try:
            if self.path.stat().st_size < end * 2:
                return None
            with self.path.open("rb") as handle:
                handle.seek(start * 2)
                data = handle.read(nbytes)
        except OSError:
            return None
        return data if len(data) == nbytes else None

    def _run(self) -> None:
        hop = round(0.02 * self.sample_rate)
        end = hop
        while True:
            stopping = self._stop.is_set()
            final = self._final_samples
            if stopping and final is not None:
                if end > final:
                    break
                if final - end > _CATCH_UP_HOPS * hop:
                    end += (final - _CATCH_UP_HOPS * hop - end) // hop * hop
            start = max(0, end - _FFT_SAMPLES)
            data = self._read_window(start, end)
            if data is None:
                if stopping:
                    break
                self._stop.wait(0.02)
                continue
            self._sample(data, start, end)
            end += hop
        # The last processed hop is the final sample time anyone can see.
        last = (end - hop) / self.sample_rate
        self._dispatch(self.detector.finalize(last))

    def _sample(self, data: bytes, start: int, end: int) -> None:
        # Get all cropped bins. The prototype's integer-width groups can drop
        # part of the band or return fewer columns at higher sample rates.
        raw = np.frombuffer(data, dtype=np.uint8)
        row, f0, f1, snr, power, self._display_floor = live_row(
            raw,
            self.sample_rate,
            self.offset_hz,
            start,
            self._display_floor,
            cols=_FFT_SAMPLES,
        )
        if row is None:
            return
        bins = np.asarray(row, dtype=np.uint8)
        edges = np.arange(_COLUMNS) * len(bins) // _COLUMNS
        row = np.maximum.reduceat(bins, edges) if len(bins) >= _COLUMNS else bins[edges]
        t = end / self.sample_rate
        self._seq += 1
        self.hub.publish_binary(pack_wf(self._seq, t, snr, power, row.tobytes()))

        self._detect(raw, end, snr, power, t)
        self._peak_snr = snr if self._peak_snr is None else max(snr, self._peak_snr)
        self._publish_live(snr, power, f0, f1, level_dbfs(power, len(raw) // 2, self.sample_rate))

    def _detect(self, raw: np.ndarray, end: int, snr: float, power: float, t: float) -> None:
        # A long FFT smears brief bursts across hop boundaries at lower rates.
        # At higher rates even the full window spans less than 5 ms.
        if self.sample_rate < _FFT_SAMPLES * 200:
            _, _, _, snr, power, _ = live_row(raw[-2048:], self.sample_rate, self.offset_hz, end - 1024, None)

        # Adjacent-band mean is on the same scale as in-channel power. Keep its
        # running floor separate from the waterfall's display percentile.
        noise = power - snr
        if self._noise_floor is None or noise < self._noise_floor:
            self._noise_floor = noise
        else:
            self._noise_floor += 0.01 * (noise - self._noise_floor)
        self._dispatch(self.detector.feed(t, power - self._noise_floor, self._noise_floor))

    def _dispatch(self, events) -> None:
        for kind, value in events:
            if kind == "keyup":
                self._publish_keyup(value)
            else:
                self._publish_onair(kind == "on", value)
        with self._lock:
            self._open = self.detector.open

    def _publish_onair(self, on: bool, t: float) -> None:
        value = {"on": on, "t": t}
        self.hub.publish("onair", value)
        self.hub.publish_state("onair", value)

    def _publish_keyup(self, span: dict) -> None:
        try:
            earlier = (mark for mark in reversed(self.marks_provider()) if mark["t"] <= span["t0"])
            mark = max(earlier, key=lambda item: item["t"], default=None)
        except (OSError, ValueError):
            mark = None
        try:
            # What was in force when the key-up *started* (the step and tags then), not when it ended.
            context = self.context_provider(span["t0"]) if self.context_provider else {}
        except Exception:  # noqa: BLE001 - a run-engine problem must never lose a key-up
            context = {}
        keyup = {
            **span,
            "tags": context.get("tags") or {},
            "step": context.get("step"),
            "marker": mark["label"] if mark else None,
        }
        with self._lock:
            self._keyups.append(keyup)
        self.hub.publish("keyup", keyup)

    def _publish_live(self, snr, power, f0, f1, level_dbfs) -> None:
        self.hub.publish_state(
            "live",
            {
                "snr_db": snr,
                "power_db": power,
                "level_dbfs": level_dbfs,
                "peak_snr_db": self._peak_snr,
                "f0": f0,
                "f1": f1,
                "keyups": len(self._keyups),
            },
        )
