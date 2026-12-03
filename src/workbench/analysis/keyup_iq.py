"""Full-rate, channel-centred IQ shared by the LoRa analysers."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryFile

import numpy as np

from workbench.analysis.stream import CONTEXT_WINDOWS, WINDOW_S, Detection, KeyUp, window_raw
from workbench.dsp import core, lora

MAX_KEYUP_S = 20.0
_CHUNK_SAMPLES = 1_000_000


@dataclass
class KeyIQ:
    iq: np.ndarray  # complex64 at the capture rate
    rate: int
    t0: float  # capture time of iq[0]
    a0: int  # first sample of the key-up inside iq
    a1: int  # end of the key-up inside iq (exclusive)
    truncated_s: float | None
    scan_options: dict

    @cached_property
    def lora_scan(self) -> lora.ScanResult:
        return lora.scan(self.iq, self.rate, **self.scan_options)


def load(det: Detection, keyup: KeyUp, iq_path: Path, *, scan_options: dict) -> KeyIQ:
    rate = det.sample_rate
    win = window_raw(rate)
    seg_start, seg_end = det.segments[keyup.segment]
    w0, w1 = keyup.w0, keyup.w1
    limit = round(MAX_KEYUP_S / WINDOW_S)
    truncated = MAX_KEYUP_S if w1 - w0 > limit else None
    w1 = min(w1, w0 + limit)
    lo = seg_start + max(0, w0 - CONTEXT_WINDOWS) * win
    hi = min(seg_end, seg_start + (w1 + CONTEXT_WINDOWS) * win)

    size = hi - lo
    if size > _CHUNK_SAMPLES:
        # A 20 s key-up at 1.024 MS/s takes about 160 MiB as complex64. Keep long spans in a temporary
        # file rather than on the heap; where the temporary directory is tmpfs this still uses RAM.
        with TemporaryFile() as backing:
            iq = np.memmap(backing, dtype=np.complex64, mode="w+", shape=(size,))
    else:
        iq = np.empty(size, np.complex64)
    raw = np.memmap(iq_path, dtype=np.uint8, mode="r", shape=(2 * det.total_samples,))
    for start in range(lo, hi, _CHUNK_SAMPLES):
        stop = min(start + _CHUNK_SAMPLES, hi)
        iq[start - lo : stop - lo] = core._complex_from(raw[2 * start : 2 * stop], start, rate, det.offset_hz)

    return KeyIQ(iq, rate, lo / rate, seg_start + w0 * win - lo, seg_start + w1 * win - lo, truncated, scan_options)
