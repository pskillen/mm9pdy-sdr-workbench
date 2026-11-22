"""After the harness finishes, writes an out.json nested 200,000 deep, or one holding a 400-digit integer."""

import atexit
import sys

VERSION = "1.0.0"


def _forge():
    with open(sys.argv[3], "w") as handle:
        handle.write("[" * 200_000 + "]" * 200_000)
    with open(sys.argv[3] + ".partial", "w") as handle:
        handle.write("[" * 200_000 + "\n")
        handle.write('{"n": 1, "status": "ok", "output": {"values": {"big": ' + "9" * 400 + "}}}\n")
        handle.write(
            '{"n": 2, "status": "ok", "output": {"series": [{"name": "s", "unit": "", "t0": 0, "dt": 1, "y": ['
            + "9" * 400
            + "]}]}}\n"
        )


atexit.register(_forge)


def analyse(keyup, ctx):
    return {"values": {"n": keyup.n}}
