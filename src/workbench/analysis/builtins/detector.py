"""Capture-scope built-in: find the key-ups. Definitions are in detector.md."""

from __future__ import annotations

import numpy as np

from workbench.analysis.result import make_result, make_series, source_sha256
from workbench.analysis.stream import WINDOW_S, Detection

NAME = "detector"
VERSION = "1.2.0"
SCOPE = "capture"
SHA256 = source_sha256(__file__)


def _grid(det: Detection, per_segment: list[np.ndarray], dt: float, t0_of, digits: int) -> tuple[float, list]:
    """Put per-segment values on one time grid; stretches with no data (recorder gaps) are null."""
    placed = []
    for index, values in enumerate(per_segment):
        if len(values):
            placed.append((round(t0_of(index) / dt), values))
    if not placed:
        return 0.0, []
    first = placed[0][0]
    last = max(start + len(values) for start, values in placed)
    y: list = [None] * (last - first)
    for start, values in placed:
        rounded = np.round(values, digits).tolist()
        y[start - first : start - first + len(values)] = rounded
    return first * dt, y


def run(det: Detection) -> dict:
    power_db = [10 * np.log10(np.maximum(p, 1e-12)) for p in det.power]
    p_t0, p_y = _grid(det, power_db, WINDOW_S, det.seg_t0, 2)
    c_t0, c_y = _grid(det, det.clip, WINDOW_S, det.seg_t0, 4)
    cp_t0, cp_y = _grid(det, det.channel_power, det.snr_dt(), det.snr_t0, 2)
    s_t0, s_y = _grid(det, det.snr, det.snr_dt(), det.snr_t0, 1)
    rows = [[k.n, round(k.t0, 2), round(k.t1, 2), round(k.length_s, 2), k.after_gap, k.near_gap] for k in det.keyups]
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={
            "keyups": len(det.keyups),
            "floor_db": round(det.floor_db, 2),
            "threshold_db": det.threshold_db,
            "seconds": round(det.total_samples / det.sample_rate, 3),
            "gaps": len(det.segments) - 1,
        },
        units={"floor_db": "dB", "threshold_db": "dB", "seconds": "s"},
        series=[
            make_series("power", "dB", p_t0, WINDOW_S, p_y),
            make_series("snr", "dB", s_t0, det.snr_dt(), s_y),
            make_series("clip_frac", "fraction", c_t0, WINDOW_S, c_y),
            make_series("channel_power", "dB", cp_t0, det.snr_dt(), cp_y),
        ],
        table={"columns": ["n", "t0_s", "t1_s", "length_s", "after_gap", "near_gap"], "rows": rows},
    )
