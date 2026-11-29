"""Key-up-scope built-in: 4-level FSK at 4800 symbols/s (M17, DMR, NXDN96). See fsk4.md."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import codec2, m17
from workbench.dsp import fsk4 as dsp
from workbench.dsp import voice as voice_levels
from workbench.store import mp3
from workbench.store.wav import write_wav

NAME = "fsk4"
VERSION = "1.3.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

MAX_ANALYSED_S = 10.0  # the eyes, the M17 decode and H(f) never read more than this much of a key-up
MIN_S = 0.29  # a shorter key-up is not analysed (0.3 s less the detector window rounding: a 0.3 s burst gets in)
RATE_TOLERANCE_HZ = 48.0
MIN_LINE = 10.0  # how far the 4800 Bd clock line must stand above the spectrum's median
PREAMBLE_SHARE = 0.10  # under this share of symbols near zero, the key-up is the preamble tone
MIN_DECISION_SNR_DB = 6.0  # under this matched eye SNR the symbol decisions are not trusted (see `reliability`)
PROTOCOLS = ("auto", "m17", "dmr", "nxdn96")
NOMINAL = {"m17": (2400.0, 800.0), "nxdn96": (2400.0, 800.0), "dmr": (1944.0, 648.0)}
VIEWS = (("raw", None), ("rrc0.5", 0.5), ("rrc0.2", 0.2))
H_BAND = (5.0, 4000.0)
H_MIN_S = 0.4
SUMMARY = (
    "Measures a 4-level FSK key-up at 4800 symbols/s (M17, DMR, NXDN96): eyes, levels, M17 decode, decoded voice "
    "and H(f)."
)
OPTIONS = (
    option(
        "protocol",
        "choice",
        "auto",
        "Which protocol's nominal levels to compare with. auto picks m17 when the decode finds an M17 sync, else none.",
        choices=PROTOCOLS,
    ),
)
_PREAMBLE = "preamble mode (the key-up is a 2400 Hz tone)"
_FSK = "4fsk mode"
_M17 = "an M17 sync was found"
_VOICE = "the M17 voice was decoded"
_TRUSTED = "4fsk mode, and the eye is open enough to trust the decisions"
VALUES = {
    "mode": value(None, "preamble (a 2400 Hz tone) or 4fsk (symbols)."),
    "symbol_rate_hz": value("Hz", "Measured symbol clock (4800 on a correct transmitter)."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "inner_share": value("fraction", "Share of matched symbols near zero (the inner levels)."),
    "symbols": value("symbols", "Symbols the matched eye was fitted on."),
    "analysed_s": value("s", "How much of the key-up was analysed (at most 10 s)."),
    "preamble_raw_peak_hz": value("Hz", "Peak of the raw discriminator on the preamble tone.", _PREAMBLE),
    "preamble_raw_rms_hz": value("Hz", "RMS of the raw discriminator on the preamble tone.", _PREAMBLE),
    "preamble_matched_hz": value("Hz", "Level of the preamble tone through the matched filter.", _PREAMBLE),
    "outer_hz": value("Hz", "Outer symbol deviation through the matched filter (2400 on ideal M17)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the matched filter (800 on ideal M17).", _FSK),
    "ratio": value("ratio", "Inner over outer deviation (0.333 on ideal M17).", _FSK),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the matched eye.", _FSK),
    "eye_open": value("fraction", "Matched eye opening: 1 is fully open, 0 or below is closed.", _FSK),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view.", _FSK),
    "eye_open_rrc02": value("fraction", "Eye opening of the alpha 0.2 root-raised-cosine view.", _FSK),
    "decisions_reliable": value(
        None, "False when the matched eye SNR is under 6 dB: the fitted levels are not measurements.", _FSK
    ),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null.", _FSK),
    "m17_sync_found": value(None, "True when the M17 decoder found a sync word."),
    "m17_frames": value("frames", "M17 frames decoded."),
    "m17_lsf_frames": value(None, "Link setup frames among them."),
    "m17_stream_frames": value(None, "Stream frames among them."),
    "m17_packet_frames": value(None, "Packet frames among them."),
    "m17_eot": value(None, "True when an end-of-transmission frame was seen."),
    "m17_frames_expected": value("frames", "Frames a 40 ms frame cadence would give over the analysed time."),
    "m17_src": value(None, "Source callsign from the link setup frame, or null."),
    "m17_dst": value(None, "Destination callsign from the link setup frame, or null."),
    "m17_lsf_crc_ok": value(None, "True when the link setup frame's CRC passed, or null with no such frame."),
    "m17_type_hex": value(None, "The link setup frame's type field as hex, or null."),
    "m17_lich_src": value(None, "Source callsign recovered from the LICH chunks of stream frames, or null."),
    "m17_lich_dst": value(None, "Destination callsign recovered from the LICH chunks, or null."),
    "voice_decoded": value(None, "True when the M17 voice was decoded to audio and written.", _M17),
    "voice_reason": value(None, "The plain reason the voice was not decoded, or null when it was.", _M17),
    "voice_codec": value("bit/s", "Codec 2 rate of the voice: 3200 or 1600.", _VOICE),
    "voice_s": value("s", "Length of the decoded audio, the silence made up for missing frames included.", _VOICE),
    "voice_frames": value("frames", "Stream frames the voice was decoded from.", _VOICE),
    "voice_frames_missing": value(
        "frames", "Frame numbers absent between the first and last decoded one: silence in the audio.", _VOICE
    ),
    "voice_frames_skipped": value(
        "frames", "A signed stream's authentication and signature frames, left out of the audio.", _VOICE
    ),
    "voice_active_share": value(
        "fraction",
        "Share of the decoded audio's 20 ms blocks that are not silence (above -55 dBFS). Near 0 is a muted microphone.",
        _VOICE,
    ),
    "voice_rms_dbfs": value(
        "dBFS",
        "RMS of the decoded speech over the blocks that are not silence (above -55 dBFS). About -20 on a healthy "
        "radio. Under -30 is quiet; under -36 is flagged as quiet voice: usually low microphone gain, or a limiter "
        "held down by a DC offset. Null when every block is silence.",
        _VOICE,
    ),
    "voice_peak_dbfs": value("dBFS", "Peak of the decoded audio.", _VOICE),
    "voice_low_share": value(
        "fraction",
        "Share of the decoded speech's energy under 300 Hz, over the blocks that are not silence (Hann-windowed 20 ms "
        "blocks, 1024-point spectra summed). About 0.15 on healthy speech. Over 0.5 is boomy; over 0.7 is flagged "
        "as bass-heavy voice: usually a DC offset, hum or rumble on the microphone signal before the encoder. Null "
        "when every block is silence.",
        _VOICE,
    ),
    "c2_energy_median": value(
        "index",
        "Median Codec 2 energy index (0-31, 1.56 dB a step) of the 3200 codec frames that are not silence, read from "
        "the bits. About 22 on a healthy radio. Under 14 the encoder got a quiet signal; under 10 usually low "
        "microphone gain. Null at 1600 or when every frame is silence.",
        _VOICE,
    ),
    "c2_lsp1_min_share": value(
        "fraction",
        "Share of those 3200 codec frames whose first LSP index is 0 (25 Hz, its minimum). Near 0 on healthy speech. "
        "Near 1 is the signature of a DC offset (or strong sub-50 Hz rumble) on the encoder's input. Null at 1600 or "
        "when every frame is silence.",
        _VOICE,
    ),
    "voice_silent": value(None, "True when voice_active_share is under 0.05: a muted microphone.", _VOICE),
    "voice_quiet": value(None, "True when voice_rms_dbfs is under -36 dBFS. A warning, not a verdict.", _VOICE),
    "voice_bass_heavy": value(None, "True when voice_low_share is over 0.7. A warning, not a verdict.", _VOICE),
    "voice_file": value(
        None, "The decoded voice's WAV (8 kHz mono) in the revision folder, e.g. fsk4/k03-voice.wav.", _VOICE
    ),
    "voice_mp3_file": value(
        None,
        "The decoded voice's MP3 (mono, 16 kHz, 24 kbit/s) in the revision folder, e.g. fsk4/k03-voice.mp3. Null when "
        "libmp3lame is not installed or the encoder failed (a note says which); the WAV is always written.",
        _VOICE,
    ),
    "ber_est": value("fraction", "Lower-bound bit error rate over the decoded frames (null when none)."),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers."),
    "protocol": value(
        None, "The protocol compared with: the project's option, or m17 when auto found a sync; else null."
    ),
    "nominal_outer_hz": value("Hz", "That protocol's nominal outer deviation.", "a protocol is set or found"),
    "nominal_inner_hz": value("Hz", "That protocol's nominal inner deviation.", "a protocol is set or found"),
    "outer_vs_nominal_pct": value(
        "%",
        "Outer deviation against the nominal, in percent.",
        "a protocol is set or found, and in 4fsk mode the eye is open enough to trust the decisions",
    ),
    "inner_vs_nominal_pct": value(
        "%", "Inner deviation against the nominal, in percent.", _TRUSTED + ", a protocol is set or found"
    ),
    "h_gain_hz_per_outer_1k": value(
        "Hz", "FM path gain at 1 kHz, per outer-level unit, from H(f).", _TRUSTED + ", 0.4 s or more"
    ),
    "h_db_35hz": value("dB", "FM path response at 35 Hz.", _TRUSTED + ", 0.4 s or more"),
    "h_db_300hz": value("dB", "FM path response at 300 Hz.", _TRUSTED + ", 0.4 s or more"),
    "h_db_2400hz": value("dB", "FM path response at 2400 Hz.", _TRUSTED + ", 0.4 s or more"),
    "h_db_3000hz": value("dB", "FM path response at 3000 Hz.", _TRUSTED + ", 0.4 s or more"),
}
UNITS = units(VALUES)
UNRELIABLE_PLAIN = (
    "H(f), the fitted outer and inner levels and the ratio are worked out from those decisions, so they are "
    "unreliable here and are not measurements."
)
GAP_NOTE = "Samples may be missing near the end of this key-up; the eye may be smeared."
HF_NOTE = (
    "H(f) is measured against ideal M17 RRC: a transmitter that shapes its symbols differently shows that "
    "shaping here as response."
)
PREAMBLE_NOTE = (
    "Preamble: a near-pure 2400 Hz tone. At the correct +-2400 Hz outer deviation it peaks at about 3.4 kHz raw "
    "and reads about 2400 Hz as RMS or matched: judge the outer level from those, not from the raw peak."
)
PREAMBLE_NO_PROTOCOL_NOTE = (
    "No protocol: a preamble has no frame to decode, so set `analysers.fsk4.options.protocol` (for example m17) "
    "to compare its level with a nominal."
)
TWO_LEVEL = "two-level or unknown 4800 Bd signal (not a 2400 Hz preamble tone)"
TONE_BAND_HZ = (2250.0, 2550.0)
TONE_SHARE = 0.8
NO_PROTOCOL_NOTE = (
    "No protocol: decode found no M17 sync and the project sets none, so there is no nominal to compare with."
)


@dataclass
class Skipped:
    """The gate said no: the key-up does not look like 4800 Bd 4FSK, so it gets no fsk4 result."""

    reason: str


def _clean(value, digits: int | None = None):
    """A JSON-safe scalar: non-finite numbers become None."""
    if value is None or isinstance(value, bool | str):
        return value
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits) if digits is not None else value


def gate(audio: KeyAudio) -> tuple[Skipped | None, float, float, int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, symbol rate, clock
    line, samples of the key-up that fall inside the cap)."""
    x = audio.core_freq[: int(MAX_ANALYSED_S * audio.rate)]
    if len(x) < MIN_S * audio.rate:
        return Skipped(f"too short ({len(x) / audio.rate:.2f} s)"), 0.0, 0.0, len(x)
    rate, line = dsp.sym_rate(x, audio.rate)
    if abs(rate - dsp.BAUD) > RATE_TOLERANCE_HZ:
        return Skipped(f"no 4800 Bd symbol clock (strongest line {rate:.0f} Hz)"), rate, line, len(x)
    if line < MIN_LINE:
        return (
            Skipped(f"4800 Bd clock line too weak ({line:.0f} x the median, needs {MIN_LINE:.0f})"),
            rate,
            line,
            len(x),
        )
    return None, rate, line, len(x)


def _is_tone(core: np.ndarray) -> bool:
    """At least 80 % of the power within 150 Hz of 2400 Hz: the M17 preamble, or any such steady tone."""
    spectrum = np.abs(np.fft.rfft(core * np.hanning(len(core)))) ** 2
    freq = np.fft.rfftfreq(len(core), 1 / dsp.F4)
    near = (freq >= TONE_BAND_HZ[0]) & (freq <= TONE_BAND_HZ[1])
    total = float(spectrum.sum())
    return total > 0 and float(spectrum[near].sum()) / total >= TONE_SHARE


def reliability(eye_snr_db: float | None) -> tuple[bool, str | None]:
    """Can the symbol decisions be trusted? H(f), the fitted levels and the ratio are decision-directed: they rebuild
    the ideal signal from the symbols the matched view decided, so on a closed eye they describe the wrong symbols.

    The test is the matched eye's SNR (the closest level gap over twice the RMS error): under `MIN_DECISION_SNR_DB`
    (6 dB, about one symbol in thirty wrong if the error were Gaussian, and in practice far worse) it fails. The
    eye opening (a 1st to 99th percentile measure) is stricter than the decisions need, so it is not the test.
    Returns (reliable, a plain reason or None)."""
    if eye_snr_db is not None and not math.isnan(eye_snr_db) and eye_snr_db >= MIN_DECISION_SNR_DB:
        return True, None  # includes inf: zero error
    reading = (
        f"{math.floor(eye_snr_db * 10) / 10:.1f} dB"
        if eye_snr_db is not None and math.isfinite(eye_snr_db)
        else "unknown"
    )
    return False, (
        f"The eye is too closed to trust the symbol decisions: its SNR is {reading}, under {MIN_DECISION_SNR_DB:g} dB, "
        f"so many symbols are decided wrongly. {UNRELIABLE_PLAIN}"
    )


def _decode(full: np.ndarray, analysed_s: float) -> tuple[dict, dict]:
    result = m17.inspect(signal.resample_poly(full, 1, 4).astype(np.float32), dsp.IN_RATE)
    frames = result["frames"]
    kinds = [frame["kind"] for frame in frames]
    first = next((frame for frame in frames if frame["kind"] == "LSF"), None)
    lich = (result.get("lich_lsf") or [None])[0]
    ber, bits, counted = dsp.ber_estimate(frames)
    values = {
        "m17_sync_found": bool(result["sync_found"]),
        "m17_frames": len(frames),
        "m17_lsf_frames": kinds.count("LSF"),
        "m17_stream_frames": kinds.count("stream"),
        "m17_packet_frames": kinds.count("packet"),
        "m17_eot": "EOT" in kinds,
        "m17_frames_expected": int(analysed_s / 0.04),
        "m17_src": first.get("source") if first else None,
        "m17_dst": first.get("destination") if first else None,
        "m17_lsf_crc_ok": bool(first.get("crc_ok")) if first else None,
        "m17_type_hex": first.get("type_hex") if first else None,
        "m17_lich_src": lich.get("source") if lich else None,
        "m17_lich_dst": lich.get("destination") if lich else None,
        "ber_est": _clean(ber, 5),
        "ber_bits": bits,
        "ber_frames": counted,
    }
    return values, result


def _one_line(error: Exception) -> str:
    return " ".join(str(error).split())[:160] or type(error).__name__


def frame_notes(frames: int, missing: int, skipped: int, capped: bool) -> list[str]:
    """The notes about which frames the decoded voice covers (the web card reads the first by its wording)."""
    notes = []
    if missing:
        notes.append(
            f"{missing} of {frames + missing} voice frames were missing: they are silent in the decoded audio."
        )
    if skipped:
        notes.append(
            f"{skipped} authentication and signature frames of a signed stream were left out of the decoded audio."
        )
    if capped:
        notes.append(f"The decoded voice covers the first {MAX_ANALYSED_S:g} s of the key-up.")
    return notes


def _voice(result: dict, n: int | None, voice_dir: Path | None, capped: bool) -> tuple[dict, list[str]]:
    """Decode the key-up's M17 voice and read its levels. Returns (values, notes). The decode never costs the eye its
    result: any failure becomes `voice_decoded` false with a plain reason. The 8 kHz WAV is written to `voice_dir`
    as `k{n:02d}-voice.wav` when both are given."""
    try:
        plan = m17.voice_plan(result)
        if plan.reason is None:
            ready, why = codec2.available()
            plan.reason = None if ready else why
        if plan.reason:
            return {"voice_decoded": False, "voice_reason": plan.reason}, []
        pcm = codec2.decode(plan.slots, plan.rate)
        read = voice_levels.measure(pcm, plan.slots, plan.rate)
        marks = voice_levels.flags(read)
        rounding = {
            "voice_s": 3,
            "voice_active_share": 3,
            "voice_rms_dbfs": 1,
            "voice_peak_dbfs": 1,
            "voice_low_share": 3,
            "c2_energy_median": 1,
            "c2_lsp1_min_share": 3,
        }
        values = {
            "voice_decoded": True,
            "voice_reason": None,
            "voice_codec": plan.rate,
            "voice_frames": plan.frames,
            "voice_frames_missing": plan.missing,
            "voice_frames_skipped": plan.skipped,
            **{key: _clean(read[key], digits) for key, digits in rounding.items()},
            **marks,
            "voice_file": None,
            "voice_mp3_file": None,
        }
        mp3_ready, mp3_why = mp3.available()
        mp3_note = None if mp3_ready else mp3_why
        if voice_dir is not None and n:
            voice_dir.mkdir(parents=True, exist_ok=True)
            name = f"k{n:02d}-voice.wav"
            write_wav(voice_dir / name, pcm, voice_levels.RATE)
            values["voice_file"] = f"{voice_dir.name}/{name}"
            if mp3_ready:
                try:
                    (voice_dir / f"k{n:02d}-voice.mp3").write_bytes(mp3.encode(pcm, voice_levels.RATE))
                    values["voice_mp3_file"] = f"{voice_dir.name}/k{n:02d}-voice.mp3"
                except Exception as error:  # noqa: BLE001  the WAV is enough: say why there is no MP3
                    mp3_note = f"MP3 not made: {_one_line(error)}"
    except Exception as error:  # noqa: BLE001
        return {"voice_decoded": False, "voice_reason": f"The voice could not be decoded: {_one_line(error)}"}, []
    notes = frame_notes(plan.frames, plan.missing, plan.skipped, capped)
    sentence = voice_levels.hint(read, marks)
    if sentence:
        notes.append(sentence)
    if mp3_note:
        notes.append(mp3_note)
    return values, notes


def _response(full: np.ndarray, reliable: bool = True) -> tuple[dict, list[dict]]:
    fr, h, coh, ref = dsp.dd_response(full)
    db = 20 * np.log10(np.maximum(h, 1e-6))
    band = (fr > H_BAND[0]) & (fr <= H_BAND[1])
    x = [round(float(v), 2) for v in fr[band]]

    def at(hz: float) -> float | None:
        return _clean(db[int(np.argmin(np.abs(fr - hz)))], 2)

    values = {
        "h_gain_hz_per_outer_1k": _clean(ref, 1),
        "h_db_35hz": at(35),
        "h_db_300hz": at(300),
        "h_db_2400hz": at(2400),
        "h_db_3000hz": at(3000),
    }
    series = [
        {
            "name": "response",
            "unit": "dB",
            "x_unit": "Hz",
            "x": x,
            "y": [_clean(v, 2) for v in db[band]],
        },
        {"name": "coherence", "unit": "", "x_unit": "Hz", "x": x, "y": [_clean(v, 3) for v in coh[band]]},
    ]
    if not reliable:  # the curve stays for the page to draw hatched; no number from it is a measurement
        series[0]["unreliable"] = True
        values = {}
    return values, series


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
    protocol: str = "auto",
    progress=None,
    n: int | None = None,
    voice_dir: Path | None = None,
) -> dict | Skipped:
    """Gate the key-up, then measure it. Returns `Skipped` (no result) or the result."""
    say = progress or (lambda frac: None)
    skipped, rate, line, n_cap = gate(audio)
    if skipped is not None:
        return skipped
    capped = n_cap < len(audio.core_freq) or audio.truncated_s is not None
    bb = audio.bb[audio.a0 : audio.a0 + min(n_cap + 1, audio.a1 - audio.a0)]
    analysed_s = len(bb) / audio.rate
    say(0.0)
    offset, full = dsp.front_end(bb)
    core = full[dsp.TRIM : -dsp.TRIM]
    say(0.1)
    made = {}
    slope = None  # the matched view is measured first: it finds the clock drift and the other views follow it
    for step, (name, alpha) in enumerate(sorted(VIEWS, key=lambda view: view[1] != 0.5)):
        made[name] = dsp.eye(core, alpha, slope)
        slope = made[name][0]["slope"] if slope is None else slope
        say(0.1 + 0.15 * (step + 1))
    views = {name: made[name] for name, _ in VIEWS}
    matched, _, symbols = views["rrc0.5"]
    share = dsp.inner_share(symbols)
    tone = _is_tone(core)
    preamble = tone or share < PREAMBLE_SHARE  # a clean tone is a preamble even when a closed eye fooled inner_share
    values: dict = {
        "mode": "preamble" if preamble else "4fsk",
        "symbol_rate_hz": _clean(rate, 2),
        "symbol_line": _clean(line, 1),
        "carrier_offset_hz": _clean(offset, 1),
        "inner_share": _clean(share, 3),
        "symbols": matched["symbols"],
        "analysed_s": _clean(analysed_s, 3),
    }
    series: list[dict] = []
    density = None
    table = None
    notes: list[str] = []
    if capped:
        notes.append(f"Only the first {MAX_ANALYSED_S:g} s of the key-up was analysed.")
    if near_gap:
        notes.append(GAP_NOTE)
    if abs(rate - dsp.BAUD) > 0.1:
        notes.append(f"The symbol clock reads {rate:.2f} Hz, not 4800: the transmitter or the dongle clock is off.")
    if preamble and not tone:
        return Skipped(TWO_LEVEL)
    if preamble:
        tone = dsp.preamble_levels(core)
        values.update(
            preamble_raw_peak_hz=_clean(tone["raw_peak_hz"], 1),
            preamble_raw_rms_hz=_clean(tone["raw_rms_hz"], 1),
            preamble_matched_hz=_clean(tone["matched_hz"], 1),
            outer_hz=_clean(tone["matched_hz"], 1),
        )
        notes.append(PREAMBLE_NOTE)
        view_radius = dsp.view_radius(views["raw"][0]["levels_hz"])
    else:
        values.update(
            outer_hz=_clean(matched["outer_hz"], 1),
            inner_hz=_clean(matched["inner_hz"], 1),
            ratio=_clean(matched["ratio"], 4),
            eye_snr_db=_clean(matched["eye_snr_db"], 1),
            eye_open=_clean(matched["eye_open"], 3),
            eye_open_raw=_clean(views["raw"][0]["eye_open"], 3),
            eye_open_rrc02=_clean(views["rrc0.2"][0]["eye_open"], 3),
        )
        view_radius = dsp.view_radius(views["raw"][0]["levels_hz"])
        reliable, reason = reliability(matched["eye_snr_db"])
        values["decisions_reliable"] = reliable
        values["decisions_reason"] = reason
        if reason:
            notes.append(reason)
        density = []
        rows = []
        for name, (info, g, _) in views.items():
            density.append(
                {
                    "name": name,
                    "x0": -1.0,
                    "dx": 1 / dsp.SPS,
                    "y0": -view_radius,
                    "dy": 2 * view_radius / dsp.DENSITY_ROWS,
                    "counts": dsp.eye_density(g, info["instants"], view_radius),
                }
            )
            level = [_clean(v, 1) for v in info["levels_hz"]]
            rows.append(
                [
                    name,
                    _clean(info["outer_hz"], 1),
                    _clean(info["inner_hz"], 1),
                    _clean(info["ratio"], 4),
                    _clean(info["eye_snr_db"], 1),
                    _clean(info["eye_open"], 3),
                    *level,
                    info["phase"],
                ]
            )
        table = {
            "columns": [
                "view",
                "outer_hz",
                "inner_hz",
                "ratio",
                "eye_snr_db",
                "eye_open",
                "level_m3_hz",
                "level_m1_hz",
                "level_p1_hz",
                "level_p3_hz",
                "phase",
            ],
            "rows": rows,
        }
    say(0.6)
    decoded, found = _decode(full, analysed_s)
    values.update(decoded)
    say(0.7)
    if values["m17_sync_found"]:
        voice_values, voice_notes = _voice(found, n, voice_dir, capped)
        values.update(voice_values)
        notes.extend(voice_notes)
    say(0.8)
    if values["ber_est"] is not None and (
        values["m17_frames"] < 0.8 * values["m17_frames_expected"] or values["ber_bits"] < 2000
    ):
        notes.append(
            f"BER covers {values['ber_frames']} of {values['m17_frames_expected']} frames; the true rate is higher."
        )
    resolved = protocol if protocol in NOMINAL else ("m17" if values["m17_sync_found"] else None)
    values["protocol"] = resolved
    if resolved is None:
        notes.append(PREAMBLE_NO_PROTOCOL_NOTE if preamble else NO_PROTOCOL_NOTE)
    else:
        nominal_outer, nominal_inner = NOMINAL[resolved]
        values["nominal_outer_hz"] = nominal_outer
        values["nominal_inner_hz"] = nominal_inner
        trusted = values.get("decisions_reliable") is not False  # a closed eye's fitted levels are not measurements
        if trusted:
            values["outer_vs_nominal_pct"] = _clean((values["outer_hz"] / nominal_outer - 1) * 100, 1)
        if not preamble and trusted:
            values["inner_vs_nominal_pct"] = _clean((values["inner_hz"] / nominal_inner - 1) * 100, 1)
    centres, counts = dsp.histogram(symbols, view_radius)
    series.append({"name": "histogram", "unit": "symbols", "x_unit": "Hz", "x": centres, "y": counts})
    if not preamble and len(core) >= H_MIN_S * dsp.F4:
        response_values, response_series = _response(full, values["decisions_reliable"])
        values.update(response_values)
        series = [*response_series, *series]
        notes.append(HF_NOTE)
    say(1.0)
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values=values,
        units={key: unit for key, unit in UNITS.items() if key in values},
        series=series,
        table=table,
        density=density,
        notes=notes,
    )
