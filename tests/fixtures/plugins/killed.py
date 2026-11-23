import os
import signal

VERSION = "1.0.0"


def analyse(keyup, ctx):
    if keyup.n == 2:
        os.kill(os.getpid(), signal.SIGKILL)
    return {"values": {"n": keyup.n}}
