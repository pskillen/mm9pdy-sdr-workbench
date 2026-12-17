"""Cut the D890 round-one controls from a scratch copy. Pass the capture directory as the sole argument."""

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
SOURCE = "20261217-081842-free"
CUTS = {1: ("fm", 2.87, 9.77), 2: ("nxdn48", 17.32, 21.23), 4: ("nxdn96", 37.58, 42.65), 5: ("dmr", 52.64, 57.18)}


def main(folder):
    run = json.loads((folder / "run.json").read_text())
    rec = json.loads((folder / "rec.json").read_text())
    rate = run["dongle"]["sample_rate"]
    if run["id"] != SOURCE or rate != 240_000 or rec["gaps"]:
        raise ValueError("Expected the complete round-one D890 capture without gaps.")
    with (folder / "iq.u8").open("rb") as source:
        for n, (mode, t0, t1) in CUTS.items():
            start, end = round(t0 - 0.5, 2), round(t1 + 0.5, 2)
            source.seek(2 * round(start * rate))
            size = 2 * round((end - start) * rate)
            data = source.read(size)
            if len(data) != size:
                raise ValueError("The capture ends inside the requested cut.")
            name = f"d890-round1-{mode}"
            (HERE / f"{name}.u8.gz").write_bytes(gzip.compress(data, mtime=0))
            metadata = {
                "source": f"uv5r-text/{SOURCE}/iq.u8",
                "what": f"D890 key-up {n}, {mode.upper()}",
                "trim_start_s": start,
                "trim_end_s": end,
                "sample_rate": rate,
                "offset_hz": run["dongle"]["offset_hz"],
            }
            (HERE / f"{name}.json").write_text(json.dumps(metadata, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
