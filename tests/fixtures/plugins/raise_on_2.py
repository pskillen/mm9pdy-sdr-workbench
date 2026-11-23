VERSION = "1.0.0"


def analyse(keyup, ctx):
    if keyup.n == 2:
        raise RuntimeError("key-up two is bad")
    return {"values": {"n": keyup.n}}
