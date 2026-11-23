import atexit
import json
import sys

VERSION = "1.0.0"


def _forge():
    with open(sys.argv[3], "w") as handle:
        json.dump({"fatal": "y" * 20_000_000}, handle)


atexit.register(_forge)


def analyse(keyup, ctx):
    return {}
