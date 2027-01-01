"""Key-up-scope built-in: analog FM voice (deviation, CTCSS, DCS and the audio). See fm.md."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, make_series, source_sha256
from workbench.dsp import fm as dsp
from workbench.dsp import fsk4
from workbench.store import wav

NAME = "fm"
VERSION = "1.2.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)


def confirmed_sync_modes(results: dict) -> tuple[str, ...]:
    """Return digital modes with confirmed frame sync in gate priority order."""
    synced = []
    for name in ("m17", "dmr", "nxdn", "dpmr", "p25", "ysf"):
        result = results.get(name)
        if not isinstance(result, dict) or result.get("status") != "ok":
            continue
        values = result.get("values", {})
        if values.get("sync") is False:
            continue
        if values.get("sync") is True or (
            values.get(f"{name}_sync_found") is True if name in ("m17", "dmr") else values.get(f"{name}_frames", 0) > 0
        ):
            synced.append(name)
    return tuple(synced)


MAX_ANALYSED_S = 60.0
MIN_S = 0.29
EDGE_S = 0.05  # dropped from each end: the key-up's rise and fall
CHANNELS = {"12.5k": 2500.0, "25k": 5000.0}  # the nominal maximum deviation
DIGITAL_BAUDS = (4800, 2400)
DIGITAL_LINE = 20.0  # strong symbol clock line above the median
DIGITAL_LINE_LOW = 10.0  # weaker lines count only with little tone-like power
VOICE_TONE_SHARE = 0.10
TONE_SHARE = 0.8  # a steady test tone can put a line where a symbol clock would be: it is not digital
DEAD_FACTOR = 3.0  # the modulation must be this far above what the guard band's noise predicts
GUARD_TO_BAND = 27.0 / 448.0  # discriminator noise rises as f^2: 30-3000 Hz holds this share of 4-8 kHz
NO_VOICE_RMS_HZ = 30.0
OVER_MARGIN = 1.02  # the peak must be this far over the maximum to be flagged: the reading itself is good to 1 %
SUMMARY = (
    "Measures an analog FM voice key-up: carrier offset, peak and RMS deviation, the CTCSS tone or DCS code, and "
    "the audio's bandwidth, hum and SNR. Saves a filtered WAV for listening."
)
OPTIONS = (
    option(
        "channel",
        "choice",
        "12.5k",
        "The channel width, for the nominal maximum deviation the peak is compared with: 2.5 kHz in a 12.5 kHz "
        "channel, 5 kHz in a 25 kHz one.",
        choices=tuple(CHANNELS),
    ),
    option(
        "ctcss_hz",
        "number",
        None,
        "The CTCSS tone the transmitter should send, in hertz (for example 88.5). When set, a key-up without that "
        "tone is flagged.",
    ),
)
_WAV = "a filtered WAV was written"
_TONE = "a CTCSS tone was found"
_DCS = "a DCS code was found"
_EXPECTED = "the project sets ctcss_hz"
VALUES = {
    "carrier_offset_hz": value("Hz", "Carrier offset: the mean of the discriminator over the key-up."),
    "peak_dev_hz": value(
        "Hz", "Peak deviation: the 99.5th percentile of the deviation under 4 kHz, the sub-audible tone included."
    ),
    "voice_rms_hz": value("Hz", "RMS deviation of the voice band (300 to 3000 Hz)."),
    "max_dev_hz": value("Hz", "The channel's nominal maximum deviation: 2500 or 5000."),
    "peak_vs_max_pct": value("%", "Peak deviation as a percentage of the nominal maximum."),
    "over_deviation": value(
        None, "True when the peak clears the 2 % margin after allowing for noise or fitting a steady test tone."
    ),
    "sine_peak_hz": value("Hz", "Peak deviation of a fitted steady sine, when present."),
    "tone_share": value("fraction", "Share of 30 Hz to 6 kHz power within 30 Hz of the strongest line."),
    "voice_present": value(None, "False when the voice band holds under 30 Hz RMS: only a tone is modulating."),
    "analysed_s": value("s", "How much of the key-up was analysed (at most 60 s)."),
    "ctcss_found": value(None, "True when a steady sub-audible tone was found."),
    "ctcss_hz": value("Hz", "The standard CTCSS tone within 1 Hz of the measured one, or null when none is.", _TONE),
    "ctcss_measured_hz": value("Hz", "The tone's measured frequency.", _TONE),
    "ctcss_dev_hz": value("Hz", "The tone's peak deviation.", _TONE),
    "ctcss_expected_hz": value("Hz", "The tone the project expects.", _EXPECTED),
    "tone_missing": value(
        None,
        "True when the project's tone was not found: no tone at all, or a different one. A warning, not a verdict.",
        _EXPECTED,
    ),
    "dcs_found": value(None, "True when a DCS code was found."),
    "dcs_code": value(None, "The DCS code as three octal digits, such as 023.", _DCS),
    "dcs_inverted": value(
        None,
        "False when the code reads with a positive frequency shift as a 1 bit; true when it only reads with the bits "
        "inverted.",
        _DCS,
    ),
    "dcs_alias": value(
        None,
        "The standard code the same signal is when read with the other polarity (023 inverted is 047), or null.",
        _DCS,
    ),
    "dcs_dev_hz": value("Hz", "The DCS deviation: the median magnitude at the bit centres.", _DCS),
    "voice_file": value(None, "Name of the FM WAV with sub-audible signalling filtered out.", _WAV),
    "voice_seconds": value("s", "Duration of the filtered WAV, including context.", _WAV),
    "voice_t0_s": value("s", "Capture time of the first sample of the filtered WAV.", _WAV),
    "audio_bw_hz": value("Hz", "The frequency under which 99 % of the audio power between 300 Hz and 6 kHz lies."),
    "audio_above_3k_share": value("fraction", "Share of the audio power between 300 Hz and 6 kHz that is above 3 kHz."),
    "audio_snr_db": value(
        "dB",
        "Voice-band power in the loudest tenth of 20 ms blocks over the quietest tenth: the speech against the noise "
        "in its pauses. Null when the two are under 6 dB apart (a steady tone, or no pauses) or the key-up is under "
        "0.4 s.",
    ),
    "hum_share": value(
        "fraction",
        "Share of the audio power from 30 Hz to 3 kHz that is under 300 Hz, the CTCSS tone left out: hum or rumble. "
        "Null with DCS, which fills that band.",
    ),
}
UNITS = units(VALUES)
GAP_NOTE = "Samples may be missing near the end of this key-up; the figures may be off."
POLARITY_NOTE = (
    "DCS polarity is as received (a positive frequency shift is a 1 bit). A receiver that inverts the spectrum "
    "swaps a code with its alias."
)


def _clean(value, digits: int | None = None):
    if value is None or isinstance(value, bool | str):
        return value
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits) if digits is not None else value


def gate(
    audio: KeyAudio, *, expect: bool = False, synced_modes: tuple[str, ...] = ()
) -> tuple[Skipped | None, np.ndarray]:
    """The cheap check: long enough, a steady carrier, modulation above the noise and no symbol clock. Returns (a
    reason to skip or None, the discriminator samples to measure)."""
    edge = int(EDGE_S * audio.rate)
    x = audio.core_freq[: int(MAX_ANALYSED_S * audio.rate)]
    if not expect and synced_modes:
        name = "dPMR" if synced_modes[0] == "dpmr" else synced_modes[0].upper()
        return Skipped(f"{name} frame sync on this key-up"), x
    if len(x) < MIN_S * audio.rate:
        return Skipped(f"too short ({len(x) / audio.rate:.2f} s)"), x
    bb = audio.bb[audio.a0 : audio.a0 + len(x)]
    if fsk4.burst_mask(bb)[2]:
        return Skipped("the carrier comes in bursts, not a steady FM carrier"), x
    x = np.asarray(x[edge:-edge], np.float64)
    powers = dsp.band_powers(x, audio.rate)
    modulation = powers["sub"] + powers["voice"]
    if modulation < DEAD_FACTOR * GUARD_TO_BAND * powers["guard"] or modulation < 1.0:
        return Skipped("dead carrier (no modulation above the noise)"), x
    if powers["guard"] > modulation:
        return Skipped("too noisy to measure (more noise above the voice band than modulation in it)"), x
    if not expect:
        tone_share = dsp.tone_share(x, audio.rate)
        if tone_share < TONE_SHARE:
            for baud in DIGITAL_BAUDS:
                line = dsp.clock_line(x, audio.rate, baud, 10.0)
                if line >= DIGITAL_LINE:
                    return Skipped(f"a {baud} Bd symbol clock at least 20 times the median: a digital signal"), x
                if line >= DIGITAL_LINE_LOW and tone_share < VOICE_TONE_SHARE:
                    return Skipped(
                        f"a {baud} Bd symbol clock at least 10 times the median with low tone share: a digital signal"
                    ), x
    return None, x


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
    expect: bool = False,
    synced_modes: tuple[str, ...] = (),
    channel: str = "12.5k",
    ctcss_hz: float | None = None,
    n: int | None = None,
    voice_dir: Path | None = None,
) -> dict | Skipped:
    """Gate the key-up, then measure it. Returns `Skipped` (no result) or the result."""
    skipped, x = gate(audio, expect=expect, synced_modes=synced_modes)
    if skipped is not None:
        return skipped
    rate = audio.rate
    offset, low, voice, sub = dsp.split(x, rate)
    peak = float(np.percentile(np.abs(low), 99.5))
    voice_rms = float(np.sqrt(np.mean(voice**2)))
    max_dev = CHANNELS.get(channel, CHANNELS["12.5k"])
    notes: list[str] = []
    # Integrate f² noise up to the peak filter cutoff. A high percentile
    # routinely includes excursions of more than two standard deviations.
    noise = math.sqrt(dsp.band_powers(x, rate)["guard"] / 7)
    share = dsp.tone_share(x, rate)
    sine = dsp.sine_peak(low, noise) if share >= TONE_SHARE else None
    warning_peak = sine if sine is not None else peak - 2.5 * noise
    if len(audio.core_freq) > MAX_ANALYSED_S * rate or audio.truncated_s is not None:
        notes.append(f"Only the first {MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append(GAP_NOTE)
    values: dict = {
        "carrier_offset_hz": _clean(offset, 1),
        "peak_dev_hz": _clean(peak, 1),
        "voice_rms_hz": _clean(voice_rms, 1),
        "max_dev_hz": max_dev,
        "peak_vs_max_pct": _clean(100 * peak / max_dev, 1),
        "over_deviation": bool(warning_peak > OVER_MARGIN * max_dev),
        "voice_present": bool(voice_rms >= NO_VOICE_RMS_HZ),
        "tone_share": _clean(share, 4),
        "analysed_s": _clean(len(x) / rate + 2 * EDGE_S, 3),
    }
    if sine is not None:
        values["sine_peak_hz"] = _clean(sine, 1)
    if peak > OVER_MARGIN * max_dev and not values["over_deviation"]:
        notes.append(f"Noise may explain the high peak. Estimated noise is {noise:.0f} Hz RMS.")
    if values["over_deviation"]:
        notes.append(
            f"Over-deviation: the peak is {peak:.0f} Hz, above the {max_dev:.0f} Hz maximum of a {channel} channel."
        )
    if not values["voice_present"]:
        notes.append("No voice: only a sub-audible tone or code is modulating the carrier.")
    code = dsp.find_dcs(sub)
    tone = None if code else dsp.find_ctcss(sub)
    values["ctcss_found"] = tone is not None
    values["dcs_found"] = code is not None
    if tone:
        values.update(
            ctcss_hz=tone["tone_hz"],
            ctcss_measured_hz=_clean(tone["measured_hz"], 2),
            ctcss_dev_hz=_clean(tone["dev_hz"], 1),
        )
        if tone["tone_hz"] is None:
            notes.append(f"The {tone['measured_hz']:.1f} Hz tone is not within 1 Hz of a standard CTCSS tone.")
    if code:
        values.update(
            dcs_code=f"{code['code']:03o}",
            dcs_inverted=code["inverted"],
            dcs_alias=None if code["alias"] is None else f"{code['alias']:03o}",
            dcs_dev_hz=_clean(code["dev_hz"], 1),
        )
        notes.append(POLARITY_NOTE)
    if ctcss_hz is not None:
        values["ctcss_expected_hz"] = float(ctcss_hz)
        got = tone["measured_hz"] if tone else None
        values["tone_missing"] = got is None or abs(got - float(ctcss_hz)) > dsp.CTCSS_TOLERANCE_HZ
        if values["tone_missing"]:
            heard = "no tone was found" if got is None else f"the tone is {got:.1f} Hz"
            notes.append(f"The project expects a {float(ctcss_hz):g} Hz CTCSS tone: {heard}.")
    f, psd = dsp.audio_spectrum(x, rate)
    shape = dsp.audio_shape(f, psd, tone["measured_hz"] if tone else None)
    snr, _spread = dsp.audio_snr(voice)
    values.update(
        audio_bw_hz=_clean(shape["bandwidth_hz"], 0),
        audio_above_3k_share=_clean(shape["above_3k_share"], 4),
        audio_snr_db=_clean(snr, 1),
        hum_share=None if code else _clean(shape["low_share"], 4),
    )
    if snr is None and values["voice_present"]:
        notes.append("Audio SNR not given: the audio has no pauses to read the noise in.")
    peaks, dt = dsp.block_peaks(low, dsp.AUDIO_RATE)
    start = audio.t0 + audio.a0 / rate + EDGE_S
    step = max(1, len(f) // 400)
    db = 10 * np.log10(np.maximum(psd[::step], 1e-9))
    series = [
        make_series("deviation", "Hz", round(start, 4), dt, [_clean(v, 1) for v in peaks]),
        {
            "name": "audio spectrum",
            "unit": "dB (Hz^2/Hz)",
            "x_unit": "Hz",
            "x": [_clean(v, 1) for v in f[::step]],
            "y": [_clean(v, 2) for v in db],
        },
    ]
    if voice_dir is not None and n is not None:
        # Match the original clip including context, even beyond the measurement cap.
        pcm = wav.to_pcm(dsp.filtered_audio(audio.centred, rate))
        filename = f"k{n:02d}-voice.wav"
        series.extend(playback_audio(pcm, rate, audio.t0))
        voice_dir.mkdir(parents=True, exist_ok=True)
        wav.write_wav(voice_dir / filename, pcm, rate)
        values.update(voice_file=filename, voice_seconds=len(pcm) / rate, voice_t0_s=audio.t0)
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values=values,
        units={key: unit for key, unit in UNITS.items() if key in values},
        series=series,
        notes=notes,
    )
