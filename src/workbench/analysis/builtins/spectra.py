"""Key-up-scope built-in: RF and audio spectrograms of one key-up. See spectra.md."""

from __future__ import annotations

import numpy as np

from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, make_spectrogram, source_sha256
from workbench.dsp import core

NAME = "spectra"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Draws the RF and audio spectrograms of each key-up for the Inspector; it reports no verdict."
OPTIONS = ()
VALUES = {
    "rf_rows": value("rows", "Time steps in the RF spectrogram (0 when the key-up is too short)."),
    "af_rows": value("rows", "Time steps in the audio spectrogram (0 when the key-up is too short)."),
}

RF_NFFT = 1024
AF_NFFT = 2048
RF_HALF_HZ = 12_500.0
AF_MAX_HZ = 4_000.0
COLUMNS = 160


def _series(name: str, x: np.ndarray, rate: int, nfft: int, keep, t0: float):
    hop = max(1, rate // 50)
    spec = core.spectrogram(x, rate, nfft, hop, keep)
    if spec is None:
        return None
    packed = core.pack(spec, cols=COLUMNS)
    used = core.spectrogram_hop(len(x), nfft, hop)
    return make_spectrogram(
        name,
        t0 + nfft / 2 / rate,
        used / rate,
        packed["f0"],
        packed["f1"],
        packed["db"],
        packed["rows"],
    )


def playback_audio(pcm: np.ndarray, rate: int, start_s: float) -> list[dict]:
    """A bounded spectrogram of the samples written to the player's mono WAV."""
    nfft = AF_NFFT if rate == 48_000 else 512 if rate == 16_000 else 256
    top_hz = 4500 if rate == 16_000 else AF_MAX_HZ
    series = _series("playback audio", pcm, rate, nfft, lambda f: (f >= 0) & (f <= top_hz), start_s)
    return [series] if series is not None else []


def run(audio: KeyAudio) -> dict:
    rate = audio.rate
    series = []
    notes = []
    rf = _series("rf", audio.bb, rate, RF_NFFT, lambda f: np.abs(f) <= RF_HALF_HZ, audio.t0)
    af = _series("af", audio.centred, rate, AF_NFFT, lambda f: (f >= 0) & (f <= AF_MAX_HZ), audio.t0)
    for item in (rf, af):
        if item is not None:
            series.append(item)
    if rf is None or af is None:
        notes.append("Key-up too short for a spectrogram.")
    if audio.truncated_s is not None:
        notes.append(
            f"Key-up longer than {audio.truncated_s:.0f} s: only the first {audio.truncated_s:.0f} s is shown."
        )
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={"rf_rows": len(rf["rows"]) if rf else 0, "af_rows": len(af["rows"]) if af else 0},
        units=units(VALUES),
        series=series,
        notes=notes,
    )
