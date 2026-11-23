#!/usr/bin/env python3
"""Misbehave on stdout: `flood.py long N` writes N characters with no newline, `flood.py lines N` writes N short lines."""

import sys

kind, count = sys.argv[1], int(sys.argv[2])
if kind == "long":
    sys.stdout.write("x" * count)
    sys.stdout.flush()
else:
    sys.stdout.write("".join(f"line {number}\n" for number in range(count)))
    sys.stdout.flush()
print()
print("end", flush=True)
