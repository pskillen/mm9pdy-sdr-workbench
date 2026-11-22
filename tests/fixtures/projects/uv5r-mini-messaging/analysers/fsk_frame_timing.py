"""Preamble length of the BK4819 2-FSK frames: count the alternating tones before the sync word (see the .md)."""

import numpy as np

from workbench.sdk import smooth_mean, verdict

VERSION = "1.0.0"
SCOPE = "keyup"
NEEDS = ["audio"]


def analyse(keyup, ctx):
    fsk2 = keyup.values.get("fsk2") or {}
    rate = fsk2.get("bit_rate")
    if not fsk2.get("sync_found") or not rate:
        return {
            "values": {"preamble_bits": None},
            "verdict": verdict("unrated", "no frame sync was found in this key-up"),
        }
    start, stop = keyup.audio_core
    tone = smooth_mean(keyup.audio[start:stop], 3)  # float64 whatever the input
    centre = (np.percentile(tone, 10) + np.percentile(tone, 90)) / 2
    flips = np.flatnonzero(np.diff(tone > centre))
    period = ctx.audio_rate / rate
    good = np.abs(np.diff(flips) - period) < 0.4 * period  # one bit apart: the 0x55 preamble flips every bit
    first = int(np.argmax(good)) if good.any() else 0
    run = 0
    for item in good[first:]:
        if not item:
            break
        run += 1
    bits = run + 1 if run else 0
    wanted = ctx.options.get("min_preamble_bits", 32)
    short = bits < wanted
    return {
        "values": {"preamble_bits": bits, "bit_rate": round(float(rate), 1)},
        "units": {"preamble_bits": "bit", "bit_rate": "bit/s"},
        "verdict": verdict(
            "warn" if short else "pass",
            f"preamble is {bits} bits; at least {wanted} wanted" if short else f"preamble is {bits} bits",
            refs=["preamble_bits"],
        ),
    }
