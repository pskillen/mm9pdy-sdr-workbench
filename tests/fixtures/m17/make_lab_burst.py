"""One-off: turn the D890 lab burst tables into `lab-burst.npz`.

Source: `tools/m17/burst_table.c`, generated in the D890 firmware repo (a read-only copy was used here). It holds
`m17_burst_q14[16340]` (preamble, LSF MM9PDY -> @ALL, 48 stream frames with a silent payload, EOT) and
`m17_preamble_q14[8020]` (the preamble alone) as Q14 int16 at 8 kHz, 4800 Bd RRC alpha 0.5.

This is a TEST INPUT only: it feeds the synthetic transmitter `workbench.sdk.synthetic.m17_lab_capture`. The built-in
`fsk4` analyser is reference-free and never reads it (no table-based BER in the core).

    python make_lab_burst.py <burst_table.c> [lab-burst.npz]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np


def table(text: str, name: str) -> np.ndarray:
    match = re.search(rf"\b{name}\[(\d+)\] = \{{(.*?)\}};", text, re.DOTALL)
    if match is None:
        raise SystemExit(f"{name} not found")
    values = np.array([int(v) for v in match.group(2).replace("\n", " ").split(",") if v.strip()], np.int16)
    if len(values) != int(match.group(1)):
        raise SystemExit(f"{name}: expected {match.group(1)} values, found {len(values)}")
    return values


def main(argv: list[str]) -> None:
    source = Path(argv[1])
    out = Path(argv[2]) if len(argv) > 2 else Path(__file__).with_name("lab-burst.npz")
    text = source.read_text()
    np.savez_compressed(out, burst=table(text, "m17_burst_q14"), preamble=table(text, "m17_preamble_q14"))
    print(out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    main(sys.argv)
