"""A plug-in for the card scenes: a lane series, an x-y series, a PNG and an SVG, a table, notes and a verdict."""

import struct
import zlib

import numpy as np

from workbench.sdk import smooth_mean, verdict

VERSION = "1.0.0"
NEEDS = ["iq"]
LANES = ["level"]


def _png(width: int, height: int) -> bytes:
    rows = b"".join(
        b"\x00" + bytes(v for x in range(width) for v in (40 + 3 * x % 200, 120, 160 - 2 * y % 120))
        for y in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="80" viewBox="0 0 160 80">'
    '<rect width="160" height="80" fill="#f4f1e6"/>'
    '<polyline points="0,60 30,50 60,20 90,45 120,15 160,30" fill="none" stroke="#0f6b6b" stroke-width="3"/>'
    "</svg>"
)


def _density() -> list[list[int]]:
    """A 20 by 24 histogram in the analyser's own units (x from 100, y from 0.2): not hertz, not symbols."""
    ys, xs = np.mgrid[0:20, 0:24]
    return np.round(80 * np.exp(-(((xs - 12) / 5.0) ** 2 + ((ys - 9) / 3.0) ** 2))).astype(int).tolist()


def analyse(keyup, ctx):
    (ctx.out_dir / "gradient.png").write_bytes(_png(96, 48))
    (ctx.out_dir / "trend.svg").write_text(_SVG, encoding="utf-8")
    step = max(1, len(keyup.iq) // 400)
    level = smooth_mean(np.abs(keyup.iq[::step]), 3)
    peak = float(level.max())
    freq = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    gain = [0.0, -0.2, -0.6, -1.8, -4.0, -8.5, -14.0]
    return {
        "values": {
            "peak_level": round(peak, 3),
            "samples": len(keyup.iq),
            "settled": peak > 0.001,
            "clipping": False,
            "mode": "narrow",
        },
        "units": {"peak_level": "counts", "samples": "samples"},
        "series": [
            {"name": "level", "unit": "counts", "t0": keyup.t0, "dt": step / ctx.sample_rate, "y": level.tolist()},
            {"name": "response", "unit": "dB", "x": freq, "x_unit": "kHz", "y": gain},
        ],
        "table": {"columns": ["band", "level dB"], "rows": [["low", -12.5], ["mid", -3.1], ["high", -18.0]]},
        "verdict": verdict("warn", "gain falls 14 dB by 3 kHz; at most 10 dB wanted", refs=["peak_level"]),
        "density": [{"name": "spread", "x0": 100.0, "dx": 5.0, "y0": 0.2, "dy": 0.05, "counts": _density()}],
        "notes": ["Measured on the channel at DC.", "inferred"],
        "images": [
            {"file": "gradient.png", "caption": "A test gradient"},
            {"file": "trend.svg", "caption": "A trend drawn as an SVG"},
        ],
    }
