"""Capture-scope built-in: find the key-ups. Definitions are in detector.md."""

from __future__ import annotations

import numpy as np

from workbench.analysis.declare import units, value
from workbench.analysis.result import make_result, make_series, source_sha256
from workbench.analysis.stream import WINDOW_S, Detection

NAME = "detector"
VERSION = "1.3.0"
SCOPE = "capture"
SHA256 = source_sha256(__file__)
SUMMARY = "Finds the key-ups (transmissions) in a recording and reports the capture's power, SNR and clipping traces."
OPTIONS = ()
VALUES = {
    "keyups": value(None, "How many key-ups were found."),
    "floor_db": value(
        "dB",
        "Noise floor: the 20th percentile of 10 ms window power over the whole capture, or over its quiet windows "
        "when a transmission fills most of it.",
    ),
    "floor_from": value(
        None,
        "Where the floor came from: capture (the whole capture), quiet (only the windows the SNR trace says hold "
        "no signal) or snr (almost no quiet windows, so a window is hot when its SNR is above the threshold).",
    ),
    "threshold_db": value(
        "dB", "How far above the floor a window must be to count as hot (10 dB unless the run says)."
    ),
    "seconds": value("s", "Length of the capture analysed."),
    "gaps": value(None, "Recorder gaps (stretches of missing samples) that split the capture."),
}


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
            "floor_from": det.floor_from,
            "threshold_db": det.threshold_db,
            "seconds": round(det.total_samples / det.sample_rate, 3),
            "gaps": len(det.segments) - 1,
        },
        units=units(VALUES),
        series=[
            make_series("power", "dB", p_t0, WINDOW_S, p_y),
            make_series("snr", "dB", s_t0, det.snr_dt(), s_y),
            make_series("clip_frac", "fraction", c_t0, WINDOW_S, c_y),
            make_series("channel_power", "dB", cp_t0, det.snr_dt(), cp_y),
        ],
        table={"columns": ["n", "t0_s", "t1_s", "length_s", "after_gap", "near_gap"], "rows": rows},
    )
