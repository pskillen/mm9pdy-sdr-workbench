"""Independent, file-only baseband source. Hz at the Nyquist sampling instant."""

import numpy as np
from scipy import fft

from tests import reference_frames
from workbench.sdk import synthetic

FS = 240000
IF = 50000
NOM = {"nx48": 1050, "nx96": 2400, "dmr": 1944, "m17": 2400, "p25": 1800, "ysf": 2700}
STANDARD = {"nx48": "sinc", "nx96": "sinc", "dmr": "rrc", "m17": "rrc50", "p25": "c4fm"}


def filters(n, sps, shape):
    f = fft.rfftfreq(n, 1 / sps)
    a = 0.5 if shape == "rrc50" else 0.2
    root = np.cos(np.pi / 2 * np.clip((f - (1 - a) / 2) / a, 0, 1))
    s = np.sinc(np.minimum(f, 0.75))
    return {
        "sinc": (root * s, root / s),
        "rrc": (root, root),
        "rrc50": (root, root),
        "inv": (root / s, root * s),
        "c4fm": (root**2 / s, s * (f <= 0.6)),
    }[shape]


def shape_hz(levels, sps, shape):
    imp = np.zeros(len(levels) * sps)
    imp[::sps] = levels * sps
    tx, rx = filters(len(imp), sps, shape)
    return fft.irfft(fft.rfft(imp) * tx), rx


def air(mode, seed, probe=""):
    rng = np.random.default_rng(seed)
    if mode.startswith("nx"):
        return reference_frames.nxdn(int(mode[-2:]), rng, probe)[0]
    if mode == "dmr":
        return [
            reference_frames.dibits(np.unpackbits(np.frombuffer(x, "u1")))
            for _, x in synthetic.dmr_bursts(3, seed=seed)
        ]
    if mode == "p25":
        return [x for _, x in synthetic.p25_frames(2, seed=seed)]
    return reference_frames.m17(rng)


def signal(mode, frames, shape, scale=1, db=0, seed=7):
    sps = 100 if mode == "nx48" else 50
    rng = np.random.default_rng(seed + 100)
    tdma = mode == "dmr"
    pre = 192 if mode == "m17" else 48
    n = len(frames) * 288 if tdma else sum(map(len, frames)) + pre + 48
    grid = np.zeros(n)
    env = np.zeros(n * sps)
    if not tdma:
        env[:] = 1
        grid[:pre] = np.tile([3, -3], 96) if mode == "m17" else rng.choice([1, -1, 3, -3], pre)
        grid[-48:] = rng.choice([1, -1, 3, -3], 48)
    j = pre
    for i, frame in enumerate(frames):
        if tdma:
            j = 8 + i * 288
            a = j * sps - sps // 2
            b = a + 132 * sps
            env[a:b] = 1
            env[a - 300 : a] = env[b : b + 300][::-1] = np.sin(np.arange(300) * np.pi / 600) ** 2
        grid[j : j + len(frame)] = np.array([1, 3, -1, -3])[frame]
        j += len(frame)
    pad = FS // 4
    outer = NOM[mode] * scale
    hz, _ = shape_hz(np.pad(grid, pad // sps) * outer / 3, sps, shape)
    env = np.pad(env, pad)

    # Idle DMR slots deliberately quantise to constant 128/128.
    iq = env * np.exp(2j * np.pi * np.cumsum(hz + IF) / FS)
    if db:
        sigma = np.sqrt(FS / 12500 / 2) * 10 ** (-db / 20)
        iq += sigma * (rng.normal(size=len(iq)) + 1j * rng.normal(size=len(iq)))
    return synthetic.to_u8(28 * iq)
