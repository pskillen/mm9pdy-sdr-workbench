"""A plug-in that returns every kind of output."""

import base64

import numpy as np

from workbench.sdk import smooth_mean, verdict

VERSION = "1.0.0"
NEEDS = ["iq", "audio"]
LANES = ["level"]
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def analyse(keyup, ctx):
    (ctx.out_dir / "plot.png").write_bytes(_PNG)
    level = smooth_mean(np.abs(keyup.iq[::100]), 5)
    return {
        "values": {
            "n": keyup.n,
            "iq_samples": len(keyup.iq),
            "audio_samples": len(keyup.audio),
            "core_start": keyup.core[0],
            "core_stop": keyup.core[1],
            "rms": np.float32(float(np.sqrt(np.mean(np.abs(keyup.iq) ** 2)))),
            "note": "short text",
            "flag": True,
            "none": None,
            "ctx_rate": ctx.sample_rate,
            "bandwidth_hz": ctx.bandwidth_hz,
            "option": ctx.options.get("answer"),
            "has_levels": "levels" in keyup.values,
        },
        "units": {"rms": "counts"},
        "series": [
            {"name": "level", "unit": "counts", "t0": keyup.t0, "dt": 100 / ctx.sample_rate, "y": level[:500]},
            {"name": "response", "unit": "dB", "x": [0, 1, 2], "x_unit": "kHz", "y": [0.0, -1.0, float("nan")]},
        ],
        "table": {"columns": ["a", "b"], "rows": [[1, "x"], [2, "y"]]},
        "verdict": verdict("pass", "everything came back", refs=["rms"]),
        "notes": ["a note"],
        "images": [{"file": "plot.png", "caption": "a pixel"}],
        "density": [{"name": "eye", "x0": -1.0, "dx": 0.5, "y0": -1.0, "dy": 0.5, "counts": [[1, 2, 3], [4, 5, 6]]}],
    }
