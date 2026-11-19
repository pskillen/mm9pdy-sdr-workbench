import os
import time
from contextlib import nullcontext

import numpy as np

from workbench.recorder.counters import BUFFER_BYTES


def _loop_file(file, nbytes: int) -> bytes:
    data = file.read(nbytes)
    missing = nbytes - len(data)
    if not missing:
        return data
    file.seek(0)
    restart = file.read(missing)
    if len(restart) == missing:
        return data + restart
    if not restart:
        raise RuntimeError("The demo IQ file became empty")

    repeats, tail = divmod(missing, len(restart))
    file.seek(tail)
    return data + restart * repeats + restart[:tail]


def _synthetic(rng, start: int, count: int, rate: int, offset: int) -> bytes:
    t = (start + np.arange(count)) / rate
    burst = t % 6 < 2
    phase = 2 * np.pi * offset * t + 2.5 * np.sin(2 * np.pi * 1000 * t)
    iq = rng.normal(127.5, 8, (count, 2))
    iq[:, 0] += 65 * burst * np.cos(phase)
    iq[:, 1] += 65 * burst * np.sin(phase)
    return iq.clip(0, 255).astype(np.uint8).tobytes()


def capture(args, write, stopped):
    if os.environ.get("WORKBENCH_DEMO_FAIL") == "busy":
        raise RuntimeError("Dongle busy: another program has it open")
    rng = np.random.default_rng(461)
    with args.demo_iq.open("rb") if args.demo_iq else nullcontext() as file:
        if file is not None:
            file.seek(0, 2)
            if file.tell() == 0 or file.tell() % 2:
                raise RuntimeError("The demo IQ file needs complete I and Q samples")
            file.seek(0)
        started = time.monotonic()
        samples = 0
        while samples < args.max_samples and not stopped():
            count = min(BUFFER_BYTES // 2, args.max_samples - samples)
            if file is None:
                data = _synthetic(rng, samples, count, args.rate, args.offset)
            else:
                data = _loop_file(file, count * 2)
            delay = started + (samples + count) / args.rate - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if not stopped():
                samples += write(data) // 2
