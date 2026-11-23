"""Cut the two D890 M17 take-3 fixtures from the owner's real run (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_take3_fixtures.py <run folder>

The run is the first real bench project (a Hyper-Link D890 on 433.950 MHz, 240 kS/s, tuned 50 kHz below the channel,
about 5 % of the samples clipped). Two slices keep the fixtures well under 1 MB together:

- `d890-take3-t5`: key-up 6 (t0 91.21 s, 1.38 s), the M17 preamble sent as a clean 2400 Hz tone.
- `d890-take3-burst`: the first 1.17 s of key-up 3 (t0 34.83 s), a closed-eye M17 burst (47 % of its symbols
  decided wrongly against the transmitted table).

Each slice keeps more than 20 % quiet windows (the detector's floor is the 20th percentile of window power).
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RATE = 240_000
SLICES = [
    # (fixture name, start s, end s, what it is)
    ("d890-take3-t5", 90.75, 92.85, "key-up 6: the M17 preamble, a 2400 Hz tone, 1.38 s"),
    ("d890-take3-burst", 34.40, 36.00, "key-up 3, first 1.17 s: a closed-eye M17 burst"),
]


def main(run: Path) -> None:
    with open(run / "iq.u8", "rb") as iq:
        for name, start, end, what in SLICES:
            first, last = round(start * RATE) * 2, round(end * RATE) * 2
            iq.seek(first)
            data = iq.read(last - first)
            (HERE / f"{name}.u8.gz").write_bytes(gzip.compress(data, 9, mtime=0))
            description = {
                "source": "d890-m17-take3/20261122-194439-free/iq.u8",
                "what": what,
                "trim_start_s": start,
                "trim_end_s": end,
                "sample_rate": RATE,
                "offset_hz": 50000,
                "frequency_hz": 433950000.0,
            }
            (HERE / f"{name}.json").write_text(json.dumps(description, indent=2) + "\n")
            print(name, len(data), "bytes of IQ")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
