"""Trim real TEXT key-ups from read-only capture folders.

Pass the 5RM run folder and the K5 run folder, in that order.
"""

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RATE = 240_000
SLICES = (("text5rm-bar", 48.38, 50.41, "goat BAR, key-up 10"), ("textk5-hello", 52.09, 53.74, "K5 HELLO, key-up 8"))


def main(folders):
    for folder, (name, start, end, what) in zip(folders, SLICES, strict=True):
        folder = Path(folder)
        record = json.loads((folder / "run.json").read_text())
        with (folder / "iq.u8").open("rb") as source:
            source.seek(round(start * RATE) * 2)
            data = source.read(round((end - start) * RATE) * 2)
        compressed = gzip.compress(data, compresslevel=9, mtime=0)
        (HERE / f"{name}.u8.gz").write_bytes(compressed)
        (HERE / f"{name}.json").write_text(
            json.dumps(
                {
                    "source": folder.name,
                    "what": what,
                    "trim_start_s": start,
                    "trim_end_s": end,
                    "sample_rate": RATE,
                    "offset_hz": record["dongle"]["offset_hz"],
                },
                indent=2,
            )
            + "\n"
        )
        print(f"{name}: {len(data)} bytes IQ, {len(compressed)} bytes compressed")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1:])
