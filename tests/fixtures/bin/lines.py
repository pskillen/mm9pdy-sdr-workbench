#!/usr/bin/env python3
"""Print N lines, DELAY seconds apart, flushing each: `lines.py 5 0.1 [prefix]`. Exit 0."""

import sys
import time

count, delay = int(sys.argv[1]), float(sys.argv[2])
prefix = sys.argv[3] if len(sys.argv) > 3 else "line"
for number in range(1, count + 1):
    print(f"{prefix} {number}", flush=True)
    time.sleep(delay)
