import os
import time
from io import BytesIO

from workbench.recorder import scenario
from workbench.recorder.counters import BUFFER_BYTES
from workbench.sdk import synthetic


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


def _scene(rate: int, offset: int) -> BytesIO:
    scene = BytesIO()
    scene.write(synthetic.demo_iq(rate, offset))
    for seed in (461, 462, 463):
        scene.write(synthetic.noise(1, fs=rate, sigma=1.2, seed=seed))
    scene.seek(0)
    return scene


def capture(args, write, stopped):
    if os.environ.get("WORKBENCH_DEMO_FAIL") == "busy":
        raise RuntimeError("Dongle busy: another program has it open")
    hold = float(os.environ.get("WORKBENCH_DEMO_START_DELAY", "0") or 0)  # test hook: hold before the first buffer
    release = time.monotonic() + hold
    while time.monotonic() < release and not stopped():
        time.sleep(0.01)
    if args.demo_scenario:
        source = scenario.load(args.demo_scenario, args.rate, args.offset)
    elif args.demo_iq:
        scenario.check_capture_rate(args.demo_iq, args.rate)
        source = args.demo_iq.open("rb")
    else:
        source = _scene(args.rate, args.offset)
    with source as file:
        file.seek(0, 2)
        if file.tell() == 0 or file.tell() % 2:
            raise RuntimeError("The demo IQ file needs complete I and Q samples")
        file.seek(0)
        started = time.monotonic()
        samples = 0  # samples kept
        produced = 0  # samples the clock has paid for, kept or not (an armed recorder keeps none)
        waiting = getattr(write, "waiting", lambda: False)
        while samples < args.max_samples and not stopped():
            count = min(BUFFER_BYTES // 2, args.max_samples - samples)
            place = file.tell()
            data = _loop_file(file, count * 2)
            produced += count
            delay = started + produced / args.rate - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if not stopped():
                kept = write(data) // 2
                samples += kept
                if not kept and waiting():
                    file.seek(place)  # armed: the scene begins when the window opens, not before
