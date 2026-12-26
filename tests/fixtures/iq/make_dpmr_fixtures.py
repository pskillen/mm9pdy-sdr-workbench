"""Cut short slices from the owner's two dPMR captures (read-only), as gzipped uint8 IQ.

    python tests/fixtures/iq/make_dpmr_fixtures.py <folder holding the two run folders>

Both runs are project rfoundry-d890 at 446.003125 MHz (dPMR446 channel 1): a Baofeng DM-1701 and a Baofeng DM-32UV,
each running RadioFoundry firmware, direct voice on Common ID 1. The first two cuts begin with 0.5 s of quiet for
the detector; the third ends with it.

- dpmr-dm1701-short: key-up 1 of 20261225-224007-free, whole (2.1 s: header, 24 frames, end). Sends plain RRC.
- dpmr-dm32-short: the first 1.5 s of key-up 6 of the same run. Close to the standard pulse, with transmit noise.
- dpmr-dm32-weak-clock: the last 2.1 s of key-up 3 of 20261225-230547-free and the quiet after it. Over the whole
  key-up, and over this part of it, the 2400 Bd line on the raw discriminator is too weak for the generic gate
  (its first 1.5 s, before speech starts, is not). The cut has no header: the IDs come from the control channel.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
CUTS = (
    ("dpmr-dm1701-short", "20261225-224007-free", 7.20, 10.00, "key-up 1, DM-1701, whole (plain RRC shaping)"),
    ("dpmr-dm32-short", "20261225-224007-free", 41.90, 43.90, "key-up 6, DM-32UV, its first 1.5 s"),
    (
        "dpmr-dm32-weak-clock",
        "20261225-230547-free",
        38.00,
        40.60,
        "the end of key-up 3, DM-32UV, weak raw 2400 Bd line",
    ),
)


def main(root: Path) -> None:
    for name, run_id, start_s, end_s, what in CUTS:
        folder = root / run_id
        run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        rec = json.loads((folder / "rec.json").read_text(encoding="utf-8"))
        dongle = run["dongle"]
        rate = dongle["sample_rate"]
        first, last = round(start_s * rate), round(end_s * rate)
        if last > rec["samples"] or rec["gaps"]:
            raise ValueError(f"Expected the complete {run_id} capture without gaps.")
        with (folder / "iq.u8").open("rb") as iq:
            iq.seek(2 * first)
            size = 2 * (last - first)
            data = iq.read(size)
        if len(data) != size:
            raise ValueError("The IQ file ends inside the fixture slice.")
        (HERE / f"{name}.u8.gz").write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
        metadata = {
            "source": f"rfoundry-d890/{run_id}/iq.u8",
            "what": what,
            "trim_start_s": start_s,
            "trim_end_s": end_s,
            "sample_rate": rate,
            "offset_hz": dongle["offset_hz"],
            "frequency_hz": run["frequency_hz"],
        }
        (HERE / f"{name}.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        print(name, len(data), "bytes of IQ")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
