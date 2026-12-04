"""Key-up-scope built-in for USB and LSB. See ssb.md."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import ssb as dsp
from workbench.dsp.fm import block_peaks
from workbench.store import wav

NAME = "ssb"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures sideband, leakage, occupied bandwidth and demodulated audio of an SSB key-up."
OPTIONS = (
    option("sideband", "choice", "auto", "Select the sideband automatically or explicitly.", ("auto", "usb", "lsb")),
    option("audio_bw_hz", "number", dsp.DEFAULT_BW_HZ, "Upper audio filter edge, from 1800 through 4500 Hz."),
)
VALUES = {
    "sideband": value(None, "Which sideband was measured, usb or lsb."),
    "sideband_source": value(None, "How the sideband was chosen, detected or project."),
    "residual_carrier_dbc": value(
        "dBc", "Residual carrier power relative to wanted sideband power.", "the line clears the noise floor"
    ),
    "opposite_sideband_suppression_db": value(
        "dB", "Wanted to mirrored sideband power ratio.", "the opposite sideband clears the noise floor"
    ),
    "rf_occupied_bw_hz": value(
        "Hz", "Width of the central 99% of in-channel RF power.", "power is clear of the filter edges"
    ),
    "audio_low_hz": value(
        "Hz", "0.5th percentile frequency of wanted audio power.", "power is clear of the filter edges"
    ),
    "audio_high_hz": value(
        "Hz", "99.5th percentile frequency of wanted audio power.", "power is clear of the filter edges"
    ),
    "mean_power_dbfs": value("dBFS", "Mean wanted sideband power relative to 127.5 squared IQ counts."),
    "peak_envelope_dbfs": value("dBFS", "99.9th-percentile wanted sideband power relative to 127.5 squared IQ counts."),
    "crest_factor_db": value("dB", "Difference between the reported peak and mean powers."),
    "analysed_s": value("s", "Usable measurement duration after trimming key-up edges."),
    "voice_file": value(None, "Basename of the normalized demodulated audio WAV.", "a WAV file was written"),
    "voice_t0_s": value("s", "Capture time of the first demodulated WAV sample.", "a WAV file was written"),
    "voice_seconds": value("s", "Duration of the demodulated audio WAV.", "a WAV file was written"),
}
UNITS = units(VALUES)


def validate_audio_bw(value: object) -> float:
    """Return a finite, supported upper audio edge."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not dsp.MIN_BW_HZ <= value <= dsp.MAX_BW_HZ:
        raise ValueError("SSB audio bandwidth must be a number from 1800 through 4500 Hz.")
    return float(value)


def validate_sideband(value: object) -> str:
    """Return the sideband option if supported."""
    if not isinstance(value, str) or value not in ("auto", "usb", "lsb"):
        raise ValueError("SSB sideband must be auto, usb or lsb.")
    return value


def _plots(spectrum: dsp.Spectrum, wanted: np.ndarray, start_s: float, upper_hz: float) -> list[dict]:
    keep = np.abs(spectrum.frequencies) <= upper_hz + 300
    peaks, block_s = block_peaks(wanted, dsp.AUDIO_RATE)
    return [
        {
            "name": "RF spectrum",
            "unit": "dBFS/Hz",
            "x_unit": "Hz",
            "x": spectrum.frequencies[keep].round(2).tolist(),
            "y": (10 * np.log10(np.maximum(spectrum.density[keep] / 127.5**2, 1e-16))).round(2).tolist(),
        },
        {
            "name": "envelope power",
            "unit": "dBFS",
            "x_unit": "s",
            "x": (start_s + (np.arange(len(peaks)) + 0.5) * block_s).round(5).tolist(),
            "y": (20 * np.log10(np.maximum(peaks / 127.5, 1e-8))).round(2).tolist(),
        },
    ]


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
    expect: bool | None = None,
    explicit: bool = False,
    sideband: str = "auto",
    audio_bw_hz: float = dsp.DEFAULT_BW_HZ,
    n: int | None = None,
    voice_dir: Path | None = None,
    playback_plot: bool = False,
) -> dict | Skipped:
    """Measure SSB and optionally write its WAV. `explicit` is the legacy name for `expect`."""
    expect = explicit if expect is None else expect
    upper_hz = validate_audio_bw(audio_bw_hz)
    sideband = validate_sideband(sideband)
    fixed = expect and sideband != "auto"
    rate = audio.rate
    edge = round(dsp.EDGE_S * rate)
    capped = min(audio.a1, audio.a0 + dsp.MAX_ANALYSED_S * rate)
    start, stop = audio.a0 + edge, capped - edge
    start_s = audio.t0 + start / rate
    minimum = dsp.MIN_FIXED_S if fixed else dsp.MIN_AUTO_S
    if stop - start < minimum * rate:
        return Skipped("Too short to measure SSB audio.")

    iq = audio.bb[start:stop]
    selected = dsp.gate(iq, rate, upper_hz, explicit=expect, sideband=sideband)
    if isinstance(selected, str):
        return Skipped(selected)
    auto_match = not expect
    if expect and len(iq) >= dsp.MIN_AUTO_S * rate:
        strict = dsp.gate(iq, rate, upper_hz, explicit=False, sideband="auto")
        auto_match = isinstance(strict, dsp.Selection) and strict.sideband == selected.sideband
    lo, hi = max(audio.a0, start - edge), min(capped, stop + edge)
    wanted = dsp.wanted_band(audio.bb[lo:hi], rate, upper_hz, selected.sideband, start - lo, stop - lo)
    power = np.abs(wanted) ** 2
    mean = float(power.mean())
    peak = float(np.percentile(power, 99.9))
    values = {
        "sideband": selected.sideband,
        "sideband_source": "project" if fixed else "detected",
        "mean_power_dbfs": round(10 * math.log10(mean / 127.5**2), 2),
        "peak_envelope_dbfs": round(10 * math.log10(peak / 127.5**2), 2),
        "crest_factor_db": round(10 * math.log10(peak / mean), 2),
        "analysed_s": round((stop - start) / rate, 3),
    }
    notes = []
    if audio.a1 > capped or audio.truncated_s is not None:
        notes.append(f"Only the first {dsp.MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append("Samples may be missing near this key-up.")
    spectrum = dsp.measure_spectrum(iq, rate, upper_hz, selected)
    if spectrum.carrier_ratio is not None:
        values["residual_carrier_dbc"] = round(10 * math.log10(spectrum.carrier_ratio), 2)
    else:
        notes.append("No residual carrier could be resolved near the marked frequency.")
    if spectrum.suppression_ratio is not None:
        values["opposite_sideband_suppression_db"] = round(10 * math.log10(spectrum.suppression_ratio), 2)
    else:
        notes.append("The opposite sideband could not be resolved above the noise.")
    if spectrum.filter_limited:
        notes.append("Signal energy reaches an analysis filter edge. Affected bandwidth readings are unavailable.")
    elif spectrum.rf_width_hz is None or spectrum.audio_edges_hz is None:
        notes.append("Signal power could not be resolved for an occupied bandwidth reading.")
    if spectrum.rf_width_hz is not None:
        values["rf_occupied_bw_hz"] = round(spectrum.rf_width_hz, 2)
    if spectrum.audio_edges_hz is not None:
        low, high = spectrum.audio_edges_hz
        values.update(audio_low_hz=round(low, 2), audio_high_hz=round(high, 2))
    series = _plots(spectrum, wanted, start_s, upper_hz)
    if voice_dir is not None and n is not None:
        voice_dir.mkdir(parents=True, exist_ok=True)
        filename = f"k{n:02d}-voice.wav"
        voice = wanted.real
        pcm = np.rint(voice * (wav.PEAK / np.max(np.abs(voice)))).astype("<i2")
        wav.write_wav(voice_dir / filename, pcm, dsp.AUDIO_RATE)
        values.update(voice_file=filename, voice_seconds=len(pcm) / dsp.AUDIO_RATE, voice_t0_s=start_s)
        if playback_plot:
            series.extend(playback_audio(pcm, dsp.AUDIO_RATE, start_s))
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
