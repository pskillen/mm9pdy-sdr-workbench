"""MP3 files from the system libmp3lame through ctypes, only when it is installed.

The library is found the way `dsp/codec2.py` finds libcodec2: a list of sonames with `ctypes.CDLL`, then a glob of the
standard library folders. Nothing here runs an external command (`ctypes.util.find_library` would start ldconfig,
gcc and ld, which the workbench never does). Without the library the decoded voice is still written as a WAV; the
card's MP3 button is disabled with `MISSING` as the reason.
"""

from __future__ import annotations

import ctypes
import glob
import threading

import numpy as np

SONAMES = ("libmp3lame.so.0", "libmp3lame.so", "libmp3lame.dylib")
LIB_DIRS = (
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    "/usr/lib64",
    "/usr/lib",
    "/usr/local/lib",
    "/opt/homebrew/lib",
)
MISSING = "MP3 not made: the LAME library (libmp3lame) is not installed on the workbench computer."
OUT_RATE = 16_000  # Hz: MPEG-2 layer III plays everywhere; LAME resamples the 8 kHz voice up to it
BITRATE = 24  # kbit/s, mono
MONO = 3  # MPEG_mode: MONO

_lock = threading.Lock()
_loaded: tuple[ctypes.CDLL | None, str | None] | None = None


def _try(name: str) -> ctypes.CDLL | None:
    try:
        return ctypes.CDLL(name)
    except OSError:
        return None


def _bind(lib: ctypes.CDLL) -> None:
    handle, integer = ctypes.c_void_p, ctypes.c_int
    for name in ("in_samplerate", "out_samplerate", "num_channels", "mode", "brate"):
        setter = getattr(lib, f"lame_set_{name}")
        setter.argtypes, setter.restype = [handle, integer], integer
    lib.lame_init.argtypes, lib.lame_init.restype = [], handle
    lib.lame_init_params.argtypes, lib.lame_init_params.restype = [handle], integer
    lib.lame_encode_buffer.argtypes = [
        handle,
        ctypes.POINTER(ctypes.c_short),
        ctypes.POINTER(ctypes.c_short),
        integer,
        ctypes.POINTER(ctypes.c_ubyte),
        integer,
    ]
    lib.lame_encode_buffer.restype = integer
    lib.lame_encode_flush.argtypes = [handle, ctypes.POINTER(ctypes.c_ubyte), integer]
    lib.lame_encode_flush.restype = integer
    lib.lame_close.argtypes, lib.lame_close.restype = [handle], integer


def _candidates() -> list[str]:
    found = [name for folder in LIB_DIRS for name in sorted(glob.glob(f"{folder}/libmp3lame.so*"))]
    return [*SONAMES, *found]


def _load() -> tuple[ctypes.CDLL | None, str | None]:
    """The first candidate that loads and has every call used here; one that lacks a symbol is passed over."""
    global _loaded
    with _lock:
        if _loaded is None:
            lib = None
            for name in _candidates():
                found = _try(name)
                if found is None:
                    continue
                try:
                    _bind(found)
                except AttributeError:
                    continue
                lib = found
                break
            _loaded = (lib, None if lib is not None else MISSING)
        return _loaded


def available() -> tuple[bool, str | None]:
    """(True, None) when libmp3lame loads and has the calls used here, else (False, the plain reason)."""
    lib, reason = _load()
    return lib is not None, reason


def reset() -> None:
    """Forget the loaded library (tests that replace the loader)."""
    global _loaded
    with _lock:
        _loaded = None


def encode(pcm: np.ndarray, rate: int) -> bytes:
    """Mono 16-bit samples at `rate` Hz as an MP3 (16 kHz, 24 kbit/s). Raises RuntimeError with the plain reason when
    the library is missing, or with a short reason when LAME refuses."""
    lib, reason = _load()
    if lib is None:
        raise RuntimeError(reason)
    samples = np.ascontiguousarray(pcm, dtype=np.int16)
    gfp = lib.lame_init()
    if not gfp:
        raise RuntimeError("MP3 not made: libmp3lame could not start an encoder.")
    try:
        lib.lame_set_in_samplerate(gfp, int(rate))
        lib.lame_set_out_samplerate(gfp, OUT_RATE)
        lib.lame_set_num_channels(gfp, 1)
        lib.lame_set_mode(gfp, MONO)
        lib.lame_set_brate(gfp, BITRATE)
        if lib.lame_init_params(gfp) < 0:
            raise RuntimeError("MP3 not made: libmp3lame refused its settings.")
        size = int(1.25 * len(samples)) + 7200
        out = (ctypes.c_ubyte * size)()
        data = samples.ctypes.data_as(ctypes.POINTER(ctypes.c_short))
        used = lib.lame_encode_buffer(gfp, data, data, len(samples), out, size)
        if used < 0:
            raise RuntimeError(f"MP3 not made: libmp3lame returned error {used}.")
        tail = (ctypes.c_ubyte * 7200)()
        flushed = lib.lame_encode_flush(gfp, tail, 7200)
        if flushed < 0:
            raise RuntimeError(f"MP3 not made: libmp3lame returned error {flushed}.")
        return bytes(out[:used]) + bytes(tail[:flushed])
    finally:
        lib.lame_close(gfp)
