"""Cut a short slice from the owner's DM-32UV NXDN96 capture (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_nxdn96_fixtures.py <run-folder>

Key-up 5 of all-modes/20261202-185047-free starts at 44.75 s. The cut begins with 0.50 s of quiet for the
detector and keeps the first second of the over, including 40 half-rate voice records.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
NAME = "nxdn96-dm32-short"
START_S, END_S = 44.25, 45.75


def main(folder: Path) -> None:
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    rec = json.loads((folder / "rec.json").read_text(encoding="utf-8"))
    dongle = run["dongle"]
    rate = dongle["sample_rate"]
    first, last = round(START_S * rate), round(END_S * rate)
    if run["id"] != "20261202-185047-free" or last > rec["samples"] or rec["gaps"]:
        raise ValueError("Expected the complete 20261202-185047-free capture without gaps.")
    with (folder / "iq.u8").open("rb") as iq:
        iq.seek(2 * first)
        size = 2 * (last - first)
        data = iq.read(size)
    if len(data) != size:
        raise ValueError("The IQ file ends inside the fixture slice.")
    (HERE / f"{NAME}.u8.gz").write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    metadata = {
        "source": "all-modes/20261202-185047-free/iq.u8",
        "what": "key-up 5, DM-32UV NXDN96 half-rate voice",
        "trim_start_s": START_S,
        "trim_end_s": END_S,
        "sample_rate": rate,
        "offset_hz": dongle["offset_hz"],
        "frequency_hz": run["frequency_hz"],
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(NAME, len(data), "bytes of IQ")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
