"""Cut the two real-capture test fixtures from their (read-only) source captures.

    python tests/fixtures/iq/make_fixtures.py <source-captures-dir>

Each source capture directory holds `iq.u8`, `meta.json` and the bench prototype's `analysis.json`. The fixture is a
trimmed copy of `iq.u8` plus a `.json` with the capture settings and the prototype's key-up values, with times
shifted by the trim. Sources are never written.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
FIXTURES = [
    # (source capture, fixture name, trim start s, trim end s)
    ("20261118-131941", "uv5r-131941", 1.0, 14.9),
    ("20261118-132456", "gd77-132456", 1.0, 7.6),
]


def make(source_root: Path, source: str, name: str, start_s: float, end_s: float) -> None:
    folder = source_root / source
    meta = json.loads((folder / "meta.json").read_text())
    prototype = json.loads((folder / "analysis.json").read_text())
    rate = int(meta["sample_rate"])
    first = round(start_s * rate) * 2
    last = round(end_s * rate) * 2
    with open(folder / "iq.u8", "rb") as iq:
        iq.seek(first)
        data = iq.read(last - first)
    (HERE / f"{name}.u8").write_bytes(data)
    segments = [
        {
            "start": round(s["start"] - start_s, 3),
            "length": s["length"],
            "offset_hz": s["offset_hz"],
            "peak_dev_hz": s["peak_dev_hz"],
        }
        for s in prototype["segments"]
    ]
    description = {
        "source": f"{source}/iq.u8",
        "trim_start_s": start_s,
        "trim_end_s": end_s,
        "sample_rate": rate,
        "offset_hz": meta["offset_hz"],
        "frequency_hz": meta["frequency_hz"],
        "gain_db": meta["gain_db"],
        "prototype_keyups": segments,
    }
    (HERE / f"{name}.json").write_text(json.dumps(description, indent=2) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for fixture in FIXTURES:
        make(Path(sys.argv[1]), *fixture)
