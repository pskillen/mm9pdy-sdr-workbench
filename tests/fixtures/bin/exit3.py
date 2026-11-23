#!/usr/bin/env python3
"""Say something on stdout and something on stderr, then exit 3."""

import sys

print("about to fail", flush=True)
print("boom", file=sys.stderr, flush=True)
sys.exit(3)
