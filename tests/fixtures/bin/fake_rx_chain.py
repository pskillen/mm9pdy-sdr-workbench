#!/usr/bin/env python3
"""A stand-in for a tool that writes a workbench results file (the DM32 `rx_chain` shape).

    fake_rx_chain.py --out FILE [--mode MODE] [--misses N] [--keyup-t SECONDS] [--picture PATH]

MODE: good (default), none (prints and writes nothing), big (over 2 MB), bad-schema, nan (NaN in a value),
fail (writes the file, then exits 3), escape (names a picture outside the run folder), outside (names a file with `..`).
"""

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

PNG_HEAD = b"\x89PNG\r\n\x1a\n"


def png() -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    row = b"\x00" + b"\x20\x80\xe0" * 8
    return (
        PNG_HEAD
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 4, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * 4))
        + chunk(b"IEND", b"")
    )


def document(args) -> dict:
    freq = [100.0 * 2**i for i in range(6)]
    gain = [0.0, -0.2, -0.9, -3.0, -8.0, -15.0]
    found = {
        "schema": "sdr-workbench.results/1",
        "producer": {"name": "rx_chain", "version": "0.4.0"},
        "scope": "run",
        "values": {"delay_ms": 38.2, "corner_hz": 240, "order": 1, "misses": args.misses},
        "units": {"delay_ms": "ms", "corner_hz": "Hz"},
        "series": [{"name": "H(f)", "unit": "dB", "x_unit": "Hz", "x": freq, "y": gain}],
        "checks": [
            {"id": "corner", "status": "pass", "reason": "240 Hz <= 300 Hz, order 1"},
            {
                "id": "misses",
                "status": "pass" if args.misses == 0 else "fail",
                "reason": "no misses in rxa_halves.tsv"
                if args.misses == 0
                else f"{args.misses} miss in rxa_halves.tsv",
            },
        ],
        "verdict": {"status": "pass" if args.misses == 0 else "fail", "reason": f"{args.misses} miss"},
        "keyups": [],
        "files": [],
        "notes": ["fake rx_chain"],
    }
    if args.keyup_t is not None:
        found["keyups"] = [{"t": args.keyup_t, "values": {"lsf_ok": True}}]
    if args.picture:
        found["files"] = [args.picture]
    if args.mode == "bad-schema":
        found["checks"][0]["status"] = "great"
        del found["producer"]
    if args.mode == "escape":
        found["files"] = ["../../../../../etc/hostname"]
    if args.mode == "outside":
        found["files"] = ["/etc/hostname"]
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", default="good")
    parser.add_argument("--misses", type=int, default=0)
    parser.add_argument("--keyup-t", type=float)
    parser.add_argument("--picture")
    args = parser.parse_args()
    print("fake rx_chain: reading the pull", flush=True)
    print("fake rx_chain: fitting the high-pass", flush=True)
    out = Path(args.out)
    if args.mode == "none":
        print("fake rx_chain: nothing to write today", flush=True)
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.picture:
        (out.parent.parent / args.picture).parent.mkdir(parents=True, exist_ok=True)
        (out.parent.parent / args.picture).write_bytes(png())
    if args.mode == "big":
        out.write_text(json.dumps({**document(args), "notes": ["x" * 400] * 6000}), encoding="utf-8")
    elif args.mode == "nan":
        text = json.dumps(document(args)).replace('"misses": 0', '"misses": NaN')
        out.write_text(text, encoding="utf-8")
    else:
        out.write_text(json.dumps(document(args), indent=2), encoding="utf-8")
    print(f"fake rx_chain: wrote {out.name}", flush=True)
    return 3 if args.mode == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
