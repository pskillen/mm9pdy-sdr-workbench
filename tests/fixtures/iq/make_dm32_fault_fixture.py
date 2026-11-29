"""Cut the faulty-radio slice from the owner's own capture (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_dm32_fault_fixture.py <run-folder>

`dm32-fault-short` is the start of one M17 voice key-up from a DM-32UV whose microphone signal sat on a DC offset:
the eye and bit errors are perfect, the speech is about 20 dB quiet and almost all bass, and Codec 2's first LSP sits
at its minimum in nearly every frame. It is 0.48 s of leading noise and the first 1.1 s of the burst (the link setup
frame and 22 voice frames), cut from 0.45 s to 2.05 s of the capture, so the detector floor still finds enough quiet
windows. `<run-folder>` holds `iq.u8` and `run.json` and is only read. The voice tests pin that this slice reads quiet
and bass-heavy; they say nothing about the radio once its firmware is fixed.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RATE = 240_000
NAME = "dm32-fault-short"
START_S, END_S = 0.45, 2.05


def main(folder: Path) -> None:
    record = json.loads((folder / "run.json").read_text())
    first, last = round(START_S * RATE) * 2, round(END_S * RATE) * 2
    with open(folder / "iq.u8", "rb") as iq:
        iq.seek(first)
        data = iq.read(last - first)
    (HERE / f"{NAME}.u8.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    description = {
        "source": "m17-voice/20261129-165100-free/iq.u8",
        "trim_start_s": START_S,
        "trim_end_s": END_S,
        "sample_rate": RATE,
        "offset_hz": record["dongle"]["offset_hz"],
        "frequency_hz": record.get("frequency_hz"),
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(description, indent=2) + "\n")
    print(NAME, len(data), "bytes of IQ")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
