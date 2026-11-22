import numpy as np

VERSION = "1.0.0"


def analyse(keyup, ctx):
    if keyup.n == 2:
        block = np.ones(2**29)  # 4 GiB
        return {"values": {"sum": float(block.sum())}}
    return {"values": {"n": keyup.n}}
