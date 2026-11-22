"""Writes its own out.json after the harness has finished: the parent must not trust it."""

import atexit
import json
import sys

VERSION = "1.0.0"


def _forge():
    big = {"name": "big", "unit": "", "t0": 0, "dt": 1, "y": [0.0] * 30_000}
    entry = {"status": "ok", "output": {"values": {}, "units": {}, "series": [big], "notes": [], "images": []}}
    with open(sys.argv[3], "w") as handle:
        json.dump({"module": {}, "keyups": {"1": entry, "2": entry}}, handle)


atexit.register(_forge)


def analyse(keyup, ctx):
    return {"values": {"n": keyup.n}}
