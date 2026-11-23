"""A demo action that pretends to be a tool with its own Python: it writes a results file for the workbench to show.

Receive only: it opens no radio and sends nothing. Given a radio letter and the run's folder it writes
`results/demo_chain.json` (a high-pass response, three checks, a picture and a CSV) in the format of
docs/reference/results-file.md. Radio B makes it exit 0 without writing the file, so the card shows what an
action that forgot its results looks like.
"""

import json
import math
import struct
import sys
import zlib
from pathlib import Path

radio = sys.argv[1] if len(sys.argv) > 1 else "A"
run_dir = Path(sys.argv[2] if len(sys.argv) > 2 else ".")

print(f"demo chain: fitting the high-pass for radio {radio}", flush=True)
if radio == "B":
    print("demo chain: radio B has no pull to read, so nothing was written", flush=True)
    sys.exit(0)

CORNER_HZ = 240.0
freqs = [round(50 * 1.35**i) for i in range(18)]
gain_db = [round(-10 * math.log10(1 + (CORNER_HZ / f) ** 2), 2) for f in freqs]

out = run_dir / "demo_chain"
out.mkdir(parents=True, exist_ok=True)
(out / "response.csv").write_text(
    "hz,db\n" + "".join(f"{f},{g}\n" for f, g in zip(freqs, gain_db, strict=True)), encoding="utf-8"
)


def picture(width: int = 320, height: int = 140) -> bytes:
    """A PNG of the response: a dark panel, a faint grid and a bright curve."""
    low, high = min(gain_db) - 1, 1.0
    pixels = [[(24, 28, 34)] * width for _ in range(height)]
    for x in range(0, width, 40):
        for y in range(height):
            pixels[y][x] = (48, 54, 62)
    for y in range(0, height, 28):
        pixels[y] = [(48, 54, 62)] * width
    top = math.log10(freqs[-1])
    bottom = math.log10(freqs[0])
    for step in range(width * 2):
        f = 10 ** (bottom + (top - bottom) * step / (width * 2 - 1))
        g = -10 * math.log10(1 + (CORNER_HZ / f) ** 2)
        x = min(width - 1, int(step / 2))
        y = min(height - 1, max(0, int((high - g) / (high - low) * (height - 1))))
        for dy in (-1, 0, 1):
            if 0 <= y + dy < height:
                pixels[y + dy][x] = (240, 180, 60)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + bytes(c for pixel in row for c in pixel) for row in pixels)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


(out / "response.png").write_bytes(picture())
results = {
    "schema": "sdr-workbench.results/1",
    "producer": {"name": "demo_chain", "version": "0.2.0"},
    "scope": "run",
    "values": {"corner_hz": CORNER_HZ, "order": 1, "delay_ms": 38.2, "misses": 0},
    "units": {"corner_hz": "Hz", "delay_ms": "ms"},
    "series": [{"name": "H(f)", "unit": "dB", "x_unit": "Hz", "x": freqs, "y": gain_db}],
    "checks": [
        {"id": "corner", "status": "pass", "reason": "240 Hz is at or under the 300 Hz limit, order 1"},
        {"id": "delay", "status": "warn", "reason": "38.2 ms is over the 35 ms target but under the 50 ms limit"},
        {"id": "misses", "status": "pass", "reason": "no misses in the pull"},
    ],
    "verdict": {"status": "warn", "reason": "delay is over target"},
    "files": ["demo_chain/response.png", "demo_chain/response.csv"],
    "notes": ["Demo numbers: this tool measures nothing."],
}
target = run_dir / "results" / "demo_chain.json"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"demo chain: wrote {target.name}", flush=True)
