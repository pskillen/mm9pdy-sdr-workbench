from typing import Literal, TypedDict


class Keyup(TypedDict):
    live_id: int
    t0: float
    t1: float


Event = tuple[Literal["on", "off"], float] | tuple[Literal["keyup"], Keyup]

# Keep decimal hop boundaries stable despite float subtraction.
_TIME_EPSILON = 1e-9


class KeyupDetector:
    def __init__(self, threshold_db=10.0, hysteresis_db=3.0, min_s=0.05, join_s=0.06):
        self.threshold_db = threshold_db
        self.hysteresis_db = hysteresis_db
        self.min_s = min_s
        self.join_s = join_s
        self._start: float | None = None
        self._pending: tuple[float, float, float] | None = None  # first on, last off, total time on air
        self._live_id = 0

    @property
    def on_air(self) -> bool:
        return self._start is not None

    @property
    def open(self) -> bool:
        """A key-up is on air, or has ended but may still join the next one, so it is not published yet."""
        return self._start is not None or self._pending is not None

    def feed(self, t: float, snr_db: float, floor_db: float) -> list[Event]:
        """Consume one hop. SNR is in dB above the supplied running floor."""
        power_db = snr_db + floor_db
        events: list[Event] = []
        if not self.on_air:
            if self._pending is not None and t - self._pending[1] >= self.join_s - _TIME_EPSILON:
                self._flush(events)
            if power_db >= floor_db + self.threshold_db:
                self._start = t
                events.append(("on", t))
        elif power_db < floor_db + self.threshold_db - self.hysteresis_db:
            events.append(("off", t))
            self._release(t)
        return events

    def finalize(self, t: float) -> list[Event]:
        """Close the stream at its final sample time, so nothing can join a pending key-up."""
        events: list[Event] = []
        if self.on_air:
            events.append(("off", t))
            self._release(t)
        if self._pending is not None:
            self._flush(events)
        return events

    def _release(self, t: float) -> None:
        # Direct DMR slots are individually shorter than the minimum. Join before filtering,
        # excluding the quiet gaps from the minimum just as the saved-capture detector does.
        start, self._start = self._start, None
        first, _, hot_s = self._pending or (start, t, 0.0)
        self._pending = (first, t, hot_s + (t - start))

    def _flush(self, events: list[Event]) -> None:
        t0, t1, hot_s = self._pending
        self._pending = None
        if hot_s >= self.min_s - _TIME_EPSILON:
            self._live_id += 1
            events.append(("keyup", {"live_id": self._live_id, "t0": t0, "t1": t1}))
