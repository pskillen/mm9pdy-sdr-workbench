"""Level readings of decoded M17 voice: how loud, how bassy, and what the Codec 2 frames say about the encoder's input.

One definition of "not silence" runs through every value: a 20 ms block of the decoded audio above `GATE_DBFS`. Codec 2
decodes digital silence at about -72 dBFS, and quiet speech from a faulty radio sat near -47, so -55 keeps speech and
drops silence. Blocks made up for missing frames are never counted. These readings are warnings for a person or a
project test to weigh, not verdicts.
"""

from __future__ import annotations

import numpy as np

from workbench.dsp import codec2

RATE = 8000
BLOCK = 160  # 20 ms at 8 kHz
GATE_DBFS = -55.0
SILENT_SHARE = 0.05  # under this share of blocks that are not silence, the microphone was muted
QUIET_DBFS = -36.0
BASS_SHARE = 0.7
LOW_HZ = 300.0
FFT = 1024
FLOOR = 1e-3  # an RMS of 0 would be minus infinity dB
LSP1_PINNED = 0.8
ENERGY_LOW = 10

_WINDOW = np.hanning(BLOCK)
_LOW_BINS = np.fft.rfftfreq(FFT, 1 / RATE) < LOW_HZ


def _db(rms: np.ndarray | float):
    return 20 * np.log10(np.maximum(rms, FLOOR) / 32768)


def measure(pcm: np.ndarray, slots: list[bytes | None], rate: int) -> dict:
    """The voice readings of `pcm` (8 kHz int16) decoded from `slots` (one entry per Codec 2 frame, `None` for a
    frame that was not received). Returns the values unrounded; keys with no data are None."""
    per_slot = len(pcm) // max(len(slots), 1) // BLOCK
    count = len(pcm) // BLOCK
    blocks = pcm[: count * BLOCK].astype(np.float64).reshape(count, BLOCK)
    made = np.repeat([slot is not None for slot in slots], per_slot)[:count]  # False for a made-up block
    level = _db(np.sqrt((blocks**2).mean(axis=1)))
    loud = made & (level > GATE_DBFS)
    heard = int(made.sum())
    out: dict = {
        "voice_s": len(pcm) / RATE,
        "voice_active_share": float(loud.sum() / heard) if heard else None,
        "voice_rms_dbfs": None,
        "voice_peak_dbfs": float(_db(np.abs(pcm).max())) if len(pcm) and np.abs(pcm).max() > 0 else None,
        "voice_low_share": None,
        "c2_energy_median": None,
        "c2_lsp1_min_share": None,
    }
    if loud.any():
        speech = blocks[loud]
        out["voice_rms_dbfs"] = float(_db(np.sqrt((speech**2).mean())))
        power = (np.abs(np.fft.rfft(speech * _WINDOW, FFT, axis=1)) ** 2).sum(axis=0)
        out["voice_low_share"] = float(power[_LOW_BINS].sum() / power.sum()) if power.sum() > 0 else None
        if rate == 3200:  # one block is one codec frame, so the same gate picks the frames
            found = [codec2.fields(slot) for slot, keep in zip(slots, loud, strict=False) if keep and slot is not None]
            out["c2_energy_median"] = float(np.median([f.energy for f in found]))
            out["c2_lsp1_min_share"] = float(np.mean([f.lsp1 == 0 for f in found]))
    return out


def flags(values: dict) -> dict:
    """The three warning flags, from unrounded or rounded values."""
    share, rms, low = values["voice_active_share"], values["voice_rms_dbfs"], values["voice_low_share"]
    return {
        "voice_silent": share is not None and share < SILENT_SHARE,
        "voice_quiet": rms is not None and rms < QUIET_DBFS,
        "voice_bass_heavy": low is not None and low > BASS_SHARE,
    }


def hint(values: dict, marks: dict) -> str | None:
    """One plain sentence on what the readings usually point at, or None when nothing is out of line. `marks` is the
    output of `flags`. The first rule that applies wins."""
    if marks["voice_silent"]:
        return "Nothing but silence was decoded: a muted microphone."
    pinned = values["c2_lsp1_min_share"]
    quiet, bass = marks["voice_quiet"], marks["voice_bass_heavy"]
    if pinned is not None and pinned > LSP1_PINNED:
        lead = "Quiet and mostly bass, with" if quiet and bass else "Mostly bass, with" if bass else "With"
        lead = "Quiet, with" if quiet and not bass else lead
        return (
            f"{lead} the first LSP at its minimum in {pinned * 100:.0f} % of frames: the microphone signal likely "
            "sits on a DC offset or strong rumble before the encoder. Check the mic path's DC blocking and gain."
        )
    if bass:
        return "Most of the energy is under 300 Hz: rumble, hum or a DC offset on the microphone signal."
    if quiet:
        return (
            "Quiet: the encoder got a weak microphone signal (mic gain, or a limiter held down by something else in "
            "the signal)."
        )
    energy = values["c2_energy_median"]
    if energy is not None and energy < ENERGY_LOW:
        return f"The encoder's energy is low (median {energy:g} of 31): low microphone gain."
    return None
