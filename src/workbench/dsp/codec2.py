"""Codec 2 voice: the system libcodec2 through ctypes, and the 3200 bit fields read straight from the bits.

The library is found once per process and used only to decode (an M17 receiver never encodes). Nothing here runs an
external command. Codec 2 adds a random phase to unvoiced sound from a generator that runs on across decoder
instances, so the same frames decoded twice in one process differ in unvoiced samples (their level does not).

The bit fields follow the c2fx project's MIT clean-room spec of the 3200 frame (`docs/spec/c2-3200.md` §2.1-2.2): a
frame is 8 bytes, bit 0 is the most significant bit of byte 0, bits 9-13 are the energy index and bits 14-18 the
first LSP delta index, both binary-reflected Gray coded. The index of the first LSP delta picks a frequency from
25, 50, ... 800 Hz, so 0 is its minimum (25 Hz). Codec 2's own source is not used.
"""

from __future__ import annotations

import ctypes
import glob
import threading
from dataclasses import dataclass

import numpy as np

MODES = {3200: 0, 1600: 2}  # bit/s -> CODEC2_MODE_*
FRAME_SIZES = {3200: (160, 8), 1600: (320, 8)}  # bit/s -> (samples, bytes) per codec frame
SONAMES = (
    "libcodec2.so.1.2",
    "libcodec2.so.1.1",
    "libcodec2.so.1.0",
    "libcodec2.so.1",
    "libcodec2.so",
    "libcodec2.dylib",
)
LIB_DIRS = (
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    "/usr/lib64",
    "/usr/lib",
    "/usr/local/lib",
    "/opt/homebrew/lib",
)
MISSING = "Codec 2 is not installed on the workbench computer (libcodec2), so the voice was not decoded."
UNEXPECTED = "an unexpected Codec 2 library (its frame sizes are not the 3200 and 1600 ones)"
ENERGY_AT, LSP1_AT, FIELD_BITS = 9, 14, 5

_lock = threading.Lock()
_loaded: tuple[ctypes.CDLL | None, str | None] | None = None


def _try(name: str) -> ctypes.CDLL | None:
    try:
        return ctypes.CDLL(name)
    except OSError:
        return None


def _bind(lib: ctypes.CDLL) -> None:
    lib.codec2_create.argtypes = [ctypes.c_int]
    lib.codec2_create.restype = ctypes.c_void_p
    lib.codec2_destroy.argtypes = [ctypes.c_void_p]
    lib.codec2_destroy.restype = None
    lib.codec2_decode.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_short), ctypes.POINTER(ctypes.c_ubyte)]
    lib.codec2_decode.restype = None
    lib.codec2_samples_per_frame.argtypes = [ctypes.c_void_p]
    lib.codec2_samples_per_frame.restype = ctypes.c_int
    lib.codec2_bytes_per_frame.argtypes = [ctypes.c_void_p]
    lib.codec2_bytes_per_frame.restype = ctypes.c_int


def _checked(lib: ctypes.CDLL) -> str | None:
    """None when the library has the calls and the frame sizes the decoder relies on, else the plain reason."""
    try:
        _bind(lib)
    except AttributeError:
        return UNEXPECTED
    for rate, mode in MODES.items():
        state = lib.codec2_create(mode)
        if not state:
            return UNEXPECTED
        try:
            if (lib.codec2_samples_per_frame(state), lib.codec2_bytes_per_frame(state)) != FRAME_SIZES[rate]:
                return UNEXPECTED
        finally:
            lib.codec2_destroy(state)
    return None


def _candidates() -> list[str]:
    """Library names to try: the known sonames, then any libcodec2 in the standard library folders. No external
    command runs (ctypes.util.find_library would start ldconfig, gcc and ld)."""
    found = [name for folder in LIB_DIRS for name in sorted(glob.glob(f"{folder}/libcodec2.so*"))]
    return [*SONAMES, *found]


def _load() -> tuple[ctypes.CDLL | None, str | None]:
    """The first candidate that loads and passes `_checked`; one with the wrong calls or frame sizes is passed over,
    and if none passes the reason is the last one found (or MISSING when nothing loaded)."""
    global _loaded
    with _lock:
        if _loaded is None:
            lib, reason = None, MISSING
            for name in _candidates():
                found = _try(name)
                if found is None:
                    continue
                why = _checked(found)
                if why is None:
                    lib, reason = found, None
                    break
                reason = why
            _loaded = (lib, reason)
        return _loaded


def available() -> tuple[bool, str | None]:
    """(True, None) when libcodec2 loads and has the expected frame sizes, else (False, the plain reason)."""
    lib, reason = _load()
    return lib is not None, reason


def reset() -> None:
    """Forget the loaded library (tests that replace the loader)."""
    global _loaded
    with _lock:
        _loaded = None


def decode(frames: list[bytes | None], rate: int = 3200) -> np.ndarray:
    """Decode codec frames (8 bytes each) to 8 kHz int16 samples: 160 per frame at 3200, 320 at 1600. A `None` frame is
    a gap and gives that many zeros. Raises RuntimeError with the plain reason when Codec 2 cannot be used."""
    lib, reason = _load()
    if lib is None:
        raise RuntimeError(reason or MISSING)
    if rate not in MODES:
        raise ValueError(f"Codec 2 rate {rate} is not 3200 or 1600")
    samples, size = FRAME_SIZES[rate]
    out = np.zeros(len(frames) * samples, dtype="<i2")
    state = lib.codec2_create(MODES[rate])
    if not state:
        raise RuntimeError(UNEXPECTED)
    try:
        for index, frame in enumerate(frames):
            if frame is None:
                continue
            if len(frame) != size:
                raise ValueError(f"a Codec 2 frame is {size} bytes, got {len(frame)}")
            block = (ctypes.c_short * samples)()
            lib.codec2_decode(state, block, (ctypes.c_ubyte * size).from_buffer_copy(frame))
            out[index * samples : (index + 1) * samples] = np.frombuffer(block, dtype="<i2")
    finally:
        lib.codec2_destroy(state)
    return out


def gray_to_binary(gray: int) -> int:
    """Undo binary-reflected Gray coding: n = g ^ (g >> 1) ^ (g >> 2) ^ ..."""
    value = gray
    shift = gray >> 1
    while shift:
        value ^= shift
        shift >>= 1
    return value


@dataclass(frozen=True)
class Fields:
    energy: int  # 0-31, 1.5625 dB a step
    lsp1: int  # first LSP delta index, 0-31; 0 is the minimum (25 Hz)


def fields(frame: bytes) -> Fields:
    """The energy index and the first LSP delta index of one 3200 frame (8 bytes)."""
    if len(frame) != 8:
        raise ValueError(f"a 3200 Codec 2 frame is 8 bytes, got {len(frame)}")
    bits = int.from_bytes(frame, "big")

    def read(at: int) -> int:
        return gray_to_binary((bits >> (64 - at - FIELD_BITS)) & ((1 << FIELD_BITS) - 1))

    return Fields(energy=read(ENERGY_AT), lsp1=read(LSP1_AT))
