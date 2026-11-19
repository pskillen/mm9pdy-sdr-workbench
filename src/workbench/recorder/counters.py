BUFFER_BYTES = 32768


class Counters:
    """Count unsigned IQ pairs and bytes clipped at either end of the ADC range."""

    def __init__(self, rate: int):
        self.rate = rate
        self.samples = 0
        self.clip_samples = 0
        self.gaps: list[dict] = []
        self.first: float | None = None
        self.elapsed = 0.0
        self._next_second = 1
        self._missing = 0
        self._window_bytes = 0
        self._window_clipped = 0
        self._clip_frac_1s = 0.0

    def on_buffer(self, data: bytes, now: float) -> None:
        if self.first is None:
            self.first = now
        self.elapsed = max(self.elapsed, now - self.first)
        clipped = data.count(0) + data.count(255)
        self.samples += len(data) // 2
        self.clip_samples += clipped
        self._window_bytes += len(data)
        self._window_clipped += clipped
        if self.elapsed >= self._next_second:
            shortfall = int(self.rate * self.elapsed) - self.samples - self._missing
            if shortfall > BUFFER_BYTES // 2:
                self.gaps.append({"at_s": round(self.elapsed, 3), "missing_samples": shortfall})
                self._missing += shortfall
            self._clip_frac_1s = self._window_clipped / self._window_bytes
            self._window_clipped = 0
            self._window_bytes = 0
            self._next_second = int(self.elapsed) + 1

    def snapshot(self) -> dict:
        if self.elapsed < 1 and self._window_bytes:
            clip = self._window_clipped / self._window_bytes
        else:
            clip = self._clip_frac_1s
        return {
            "samples": self.samples,
            "expected_samples": int(self.rate * self.elapsed),
            "elapsed_s": self.elapsed,
            "clip_frac_1s": clip,
            "clip_samples": self.clip_samples,
            "gaps": list(self.gaps),
        }
