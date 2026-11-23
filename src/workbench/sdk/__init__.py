"""The workbench SDK: everything a project's own analyser may import (plus numpy and scipy).

```python
from workbench.sdk import verdict, smooth_mean, synthetic

VERSION = "1.0.0"
NEEDS = ["audio"]


def analyse(keyup, ctx):
    level = float(abs(keyup.audio).mean())
    return {"values": {"mean_abs_hz": level}, "verdict": verdict("pass", "looks fine")}
```

Numerics: `smooth_mean` (and anything else here that accumulates) works in float64. A float32 running sum over
millions of samples silently loses its low digits and a moving average built on it drifts, so do the same in your own
code: `np.cumsum(x, dtype=np.float64)`.
"""

from __future__ import annotations

import numpy as np

from workbench.sdk import synthetic
from workbench.sdk.run import Run
from workbench.sdk.types import Capture, Context, Keyup, SdkError

__all__ = ["Capture", "Context", "Keyup", "Run", "SdkError", "smooth_mean", "synthetic", "verdict"]

VERDICT_STATUSES = ("pass", "warn", "fail", "unrated")


def verdict(status: str, reason: str, refs: list[str] | None = None) -> dict:
    """A verdict for the result's `verdict` field. `status` is "pass", "warn", "fail" or "unrated" (use that when the
    analyser could not judge, for example no frame was found); `reason` is one plain sentence (at most 200
    characters); `refs` optionally names the values or series the verdict rests on. A Python test's `refs` are the
    numbers of the other key-ups it compared with (`refs=[prev.n]`)."""
    if status not in VERDICT_STATUSES:
        raise SdkError(f"verdict status must be one of {', '.join(VERDICT_STATUSES)}, not {status!r}")
    out: dict = {"status": status, "reason": str(reason)}
    if refs:
        out["refs"] = [str(ref) for ref in refs]
    return out


def smooth_mean(x, n: int) -> np.ndarray:
    """Moving average of `x` over `n` samples, centred, the same length as `x`, as float64. Near either end the
    window shrinks to the samples that exist, so there is no zero padding and no edge droop. The sum is accumulated
    in float64 whatever the input type."""
    values = np.asarray(x, dtype=np.float64)
    if values.ndim != 1:
        raise SdkError("smooth_mean needs a one-dimensional array")
    n = int(n)
    if n < 1:
        raise SdkError("smooth_mean needs a window of at least 1 sample")
    if n == 1 or len(values) == 0:
        return values.copy()
    total = np.concatenate(([0.0], np.cumsum(values, dtype=np.float64)))
    index = np.arange(len(values))
    lo = np.maximum(index - n // 2, 0)
    hi = np.minimum(index - n // 2 + n, len(values))
    return (total[hi] - total[lo]) / (hi - lo)
