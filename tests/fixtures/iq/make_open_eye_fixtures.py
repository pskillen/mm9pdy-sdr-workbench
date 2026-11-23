"""Cut two small open-eye slices from the real M17 captures (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_open_eye_fixtures.py <source-captures-dir>

They pin the false-alarm side of the fsk4 reliability gate on real data: both must stay `decisions_reliable`.
`m17-154528-short` (clipped, overloaded dongle; whole key-up 7.2 dB) is 1.1 s of its burst from 0.6 s in, after 0.5 s
of noise. `m17-155000-short` (clean, MM9PDY to ECHO; whole key-up 8.8 dB) is 0.5 s of its leading noise joined to 1.2 s
from the middle of the burst. Not the start of that burst: its first 1.5 s is a transmitter start-up whose eye is
poor (a 1.1 s slice from the start reads -0.5 dB), see the fsk4 doc's known gaps.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RATE = 240_000
SLICES = [
    # (source capture, fixture name, start s, end s)
    ("20261118-154528", "m17-154528-short", 2.2, 3.9),
    ("20261118-155000", "m17-155000-short", 2.4, 3.6),
]


def main(root: Path) -> None:
    for source, name, start, end in SLICES:
        meta = json.loads((root / source / "meta.json").read_text())
        with open(root / source / "iq.u8", "rb") as iq:
            iq.seek(round(start * RATE) * 2)
            data = iq.read((round(end * RATE) - round(start * RATE)) * 2)
            if name == "m17-155000-short":  # the burst's quiet lead-in is too short here: prepend 0.5 s of noise
                iq.seek(round(0.2 * RATE) * 2)
                data = iq.read(round(0.5 * RATE) * 2) + data
        (HERE / f"{name}.u8.gz").write_bytes(gzip.compress(data, 9, mtime=0))
        description = {
            "source": f"{source}/iq.u8",
            "trim_start_s": start,
            "trim_end_s": end,
            "sample_rate": RATE,
            "offset_hz": meta["offset_hz"],
            "frequency_hz": meta["frequency_hz"],
        }
        (HERE / f"{name}.json").write_text(json.dumps(description, indent=2) + "\n")
        print(name, len(data), "bytes of IQ")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
