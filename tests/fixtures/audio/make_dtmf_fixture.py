"""Regenerate the cleared DTMF clip from a capture folder passed on the command line."""

import gzip
import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python make_dtmf_fixture.py CAPTURE_FOLDER")
    source = Path(sys.argv[1]) / "analysis/rev-1/clips/k01.wav"
    target = Path(__file__).with_name("dtmf-k01.wav.gz")
    data = gzip.compress(source.read_bytes(), compresslevel=9, mtime=0)
    target.write_bytes(data)
    print(f"{target.name}: {len(data)} bytes")


if __name__ == "__main__":
    main()
