"""Cut two short DMR slices from the owner's own DM-32UV capture (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_dmr_fixtures.py <run-folder>

The capture is a DM-32UV trial build sending DMR in simplex on colour code 1, group call 2357910 to talkgroup 9. It
has a poor DMR signal (a closed eye, pattern-dependent bit errors). Each slice is 0.5 s of leading noise and the first
1.5 s of an over, so the detector floor still finds enough quiet windows:

- `dmr-silent-short`: key-up 1 (silent: nobody speaking), cut from 1.21 s to 3.21 s of the capture;
- `dmr-speech-short`: key-up 2 (speech), cut from 10.02 s to 12.02 s.

`<run-folder>` holds `iq.u8` and `run.json` and is only read. The tests pin the real-radio decode (MS SYNCs, the
rotating embedded LC, a non-Null burst F) and that the speech over reads worse than the silent one.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RATE = 240_000
SLICES = {"dmr-silent-short": (1.21, 3.21, "key-up 1, silent"), "dmr-speech-short": (10.02, 12.02, "key-up 2, speech")}


def main(folder: Path) -> None:
    record = json.loads((folder / "run.json").read_text())
    for name, (start_s, end_s, what) in SLICES.items():
        first, last = round(start_s * RATE) * 2, round(end_s * RATE) * 2
        with open(folder / "iq.u8", "rb") as iq:  # read only: the owner's folder is never written
            iq.seek(first)
            data = iq.read(last - first)
        (HERE / f"{name}.u8.gz").write_bytes(gzip.compress(data, 9, mtime=0))
        description = {
            "source": "dmr-voice/20261129-205703-free/iq.u8",
            "what": what,
            "trim_start_s": start_s,
            "trim_end_s": end_s,
            "sample_rate": RATE,
            "offset_hz": record["dongle"]["offset_hz"],
            "frequency_hz": record.get("frequency_hz"),
        }
        (HERE / f"{name}.json").write_text(json.dumps(description, indent=2) + "\n")
        print(name, len(data), "bytes of IQ")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
