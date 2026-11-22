import time

VERSION = "1.0.0"


def analyse(keyup, ctx):
    if keyup.n == 2:
        time.sleep(999)
    return {"values": {"n": keyup.n}}
