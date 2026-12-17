"""Cut a short slice from the owner's UV-5R Mini / D890 NXDN48 capture (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_nxdn48_fixtures.py <run-folder>

Key-up 2 of uv5r-text/20261216-175234-free starts at 22.42 s and lasts 5.04 s. The cut begins with 0.50 s of quiet
for the detector and keeps the first 3.5 s of the over (the file size budget is about 400 KB gzipped). The signal is
weak: its eye SNR is about 5 dB through the NXDN filter.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
NAME = "nxdn48-d890-short"
START_S, END_S = 21.92, 25.92


def main(folder: Path) -> None:
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    rec = json.loads((folder / "rec.json").read_text(encoding="utf-8"))
    dongle = run["dongle"]
    rate = dongle["sample_rate"]
    first, last = round(START_S * rate), round(END_S * rate)
    if folder.name != "20261216-175234-free" or last > rec["samples"] or rec["gaps"]:
        raise ValueError("Expected the complete 20261216-175234-free capture without gaps.")
    with (folder / "iq.u8").open("rb") as iq:
        iq.seek(2 * first)
        size = 2 * (last - first)
        data = iq.read(size)
    if len(data) != size:
        raise ValueError("The IQ file ends inside the fixture slice.")
    (HERE / f"{NAME}.u8.gz").write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    metadata = {
        "source": "uv5r-text/20261216-175234-free/iq.u8",
        "what": "key-up 2, weak NXDN48 (2400 Bd 4FSK)",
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
