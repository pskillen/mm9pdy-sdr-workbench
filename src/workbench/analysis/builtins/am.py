"""Key-up-scope built-in for coherent full-carrier AM. See am.md."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import am as dsp
from workbench.dsp.fm import audio_snr
from workbench.store import wav

NAME = "am"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures the carrier, signed modulation and audio of a full-carrier AM key-up."
OPTIONS = (
    option(
        "audio_bw_hz",
        "number",
        dsp.DEFAULT_BW_HZ,
        "Upper audio filter edge, from 1800 through 4500 Hz. The RF channel passes this width on both sides.",
    ),
)
_MODULATION = "AM modulation was measured"
_AUDIO = "voice-band AM modulation was measured"
_VALUES_WITH_FILE = "a WAV file was written"
VALUES = {
    "carrier_dbfs": value("dBFS", "Fitted carrier level, relative to 127.5 IQ counts."),
    "carrier_offset_hz": value("Hz", "Fitted carrier frequency relative to the marked frequency."),
    "positive_depth_pct": value("%", "99.5th percentile of signed modulation relative to the carrier.", _MODULATION),
    "negative_depth_pct": value("%", "Magnitude of the 0.5th percentile of signed modulation.", _MODULATION),
    "mean_abs_depth_pct": value("%", "Mean absolute signed modulation relative to the carrier.", _MODULATION),
    "over_modulation": value(None, "True when the envelope repeatedly crosses below zero.", _MODULATION),
    "audio_rms_pct": value("%", "Voice-band RMS amplitude relative to the carrier.", _AUDIO),
    "audio_bw_hz": value("Hz", "Frequency below which 99% of the measured voice-band power lies.", _AUDIO),
    "hum_share": value("fraction", "Share of modulation power from 30 Hz to the upper edge below 300 Hz.", _MODULATION),
    "audio_pause_contrast_db": value(
        "dB", "Loud-to-quiet voice-band block power ratio.", "distinct pauses were measured"
    ),
    "analysed_s": value("s", "Usable measurement duration after trimming key-up edges."),
    "voice_file": value(None, "Basename of the normalized demodulated audio WAV.", _VALUES_WITH_FILE),
    "voice_t0_s": value("s", "Capture time of the first demodulated WAV sample.", "a WAV file was written"),
    "voice_seconds": value("s", "Duration of the demodulated audio WAV.", _VALUES_WITH_FILE),
}
UNITS = units(VALUES)


def validate_audio_bw(value: object) -> float:
    """Return a finite, supported upper audio edge."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not dsp.MIN_BW_HZ <= value <= dsp.MAX_BW_HZ:
        raise ValueError("AM audio bandwidth must be a number from 1800 through 4500 Hz.")
    return float(value)


def _envelope_series(signed_pct: np.ndarray, start: float, rate: int) -> dict:
    size = max(1, math.ceil(len(signed_pct) / 300))
    last_start = len(signed_pct) // size * size
    blocks = signed_pct[:last_start].reshape(-1, size)
    positions = np.sort(np.column_stack([blocks.argmin(axis=1), blocks.argmax(axis=1)]), axis=1)
    indices = (positions + np.arange(len(blocks))[:, None] * size).ravel()
    if last_start < len(signed_pct):
        tail = signed_pct[last_start:]
        indices = np.append(indices, last_start + np.sort([tail.argmin(), tail.argmax()]))
    indices = np.unique(indices)
    return {
        "name": "signed envelope",
        "unit": "%",
        "x_unit": "s",
        "x": (start + indices / rate).round(5).tolist(),
        "y": signed_pct[indices].round(2).tolist(),
    }


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
    expect: bool | None = None,
    explicit: bool = False,
    audio_bw_hz: float = dsp.DEFAULT_BW_HZ,
    n: int | None = None,
    voice_dir: Path | None = None,
    playback_plot: bool = False,
) -> dict | Skipped:
    """Measure AM and optionally write its WAV. `explicit` is the legacy name for `expect`."""
    upper_hz = validate_audio_bw(audio_bw_hz)
    rate = audio.rate
    edge = round(dsp.EDGE_S * rate)
    capped = min(audio.a1, audio.a0 + dsp.MAX_ANALYSED_S * rate)
    start, stop = audio.a0 + edge, capped - edge
    start_s = audio.t0 + start / rate
    if stop - start < dsp.MIN_ANALYSED_S * rate:
        return Skipped("Too short to measure AM audio.")

    expect = explicit if expect is None else expect
    iq = audio.bb[start:stop]
    carrier = dsp.gate(iq, rate, upper_hz, explicit=expect)
    if isinstance(carrier, str):
        return Skipped(carrier)
    auto_match = not expect or not isinstance(dsp.gate(iq, rate, upper_hz, explicit=False), str)
    lo, hi = max(0, start - 2 * edge), min(len(audio.bb), stop + 2 * edge)
    signed, offset, amplitude = dsp.coherent(audio.bb[lo:hi], rate, carrier.offset_hz, start - lo, stop - lo)
    values = {
        "carrier_dbfs": round(20 * math.log10(amplitude / 127.5), 2),
        "carrier_offset_hz": round(offset, 2),
        "analysed_s": round((stop - start) / rate, 3),
    }
    notes, series = [], []
    if audio.a1 > capped or audio.truncated_s is not None:
        notes.append(f"Only the first {dsp.MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append("Samples may be missing near this key-up.")
    if carrier.modulated:
        channel = dsp.envelope(signed, rate, upper_hz)[start - lo : stop - lo]
        signed_pct = channel / amplitude * 100
        modulation = signed_pct - 100
        negative, positive = np.percentile(modulation, [0.5, 99.5])
        margin = max(0.01 * amplitude, 5 * math.sqrt(carrier.noise_density * (upper_hz + 300)))
        over = dsp.phase_reversals(channel, margin)
        values.update(
            positive_depth_pct=round(max(0.0, float(positive)), 2),
            negative_depth_pct=round(max(0.0, float(-negative)), 2),
            mean_abs_depth_pct=round(float(np.mean(np.abs(modulation))), 2),
            over_modulation=over,
        )
        if over:
            notes.append("Over-modulation. The signed envelope repeatedly drops below zero.")
        frequencies, power = dsp.spectrum(modulation, rate)
        hum, bandwidth = dsp.spectrum_metrics(frequencies, power, upper_hz)
        values["hum_share"] = round(hum, 4)
        series.append(_envelope_series(signed_pct, start_s, rate))
        keep = frequencies <= upper_hz + 300
        series.append(
            {
                "name": "audio spectrum",
                "unit": "dB (%²/Hz)",
                "x_unit": "Hz",
                "x": frequencies[keep].tolist(),
                "y": (10 * np.log10(np.maximum(power[keep], 1e-12))).astype(float).round(2).tolist(),
            }
        )
        if carrier.voice_present and bandwidth is not None:
            voice = dsp.voice_audio(signed, rate, upper_hz, start - lo, stop - lo)
            values.update(
                audio_rms_pct=round(float(np.sqrt(np.mean(voice**2))) / amplitude * 100, 2), audio_bw_hz=bandwidth
            )
            contrast, _ = audio_snr(voice, dsp.AUDIO_RATE)
            if contrast is not None:
                values["audio_pause_contrast_db"] = round(contrast, 1)
            if voice_dir is not None and n is not None:
                voice_dir.mkdir(parents=True, exist_ok=True)
                filename = f"k{n:02d}-voice.wav"
                pcm = np.rint(voice * (wav.PEAK / np.max(np.abs(voice)))).astype("<i2")
                wav.write_wav(voice_dir / filename, pcm, dsp.AUDIO_RATE)
                values.update(voice_file=filename, voice_seconds=len(pcm) / dsp.AUDIO_RATE, voice_t0_s=start_s)
                if playback_plot:
                    series.extend(playback_audio(pcm, dsp.AUDIO_RATE, start_s))
        else:
            notes.append("No voice-band audio above the noise.")
    else:
        notes.append("No usable AM audio. Only the carrier was measured.")
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values=values,
        units={key: unit for key, unit in UNITS.items() if key in values},
        series=series,
        notes=notes,
        auto_mode_match=auto_match,
    )
