import numpy as np

VERSION = "1.0.0"
SCOPE = "capture"


def analyse(capture, ctx):
    total, power = 0, 0.0
    for chunk in capture.iq_chunks(0.5):
        total += len(chunk)
        power += float(np.sum(np.abs(chunk) ** 2, dtype=np.float64))
    return {
        "values": {
            "samples": total,
            "file_samples": capture.total_samples,
            "keyups": len(capture.keyups),
            "first_slice": len(capture.iq_slice(0, 1000)),
        }
    }
