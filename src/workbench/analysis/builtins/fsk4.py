"""Key-up-scope built-in: 4-level FSK at 4800 symbols/s (M17, DMR, NXDN96). See fsk4.md."""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis.declare import option, units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import codec2, dmr, m17
from workbench.dsp import fsk4 as dsp
from workbench.dsp import voice as voice_levels
from workbench.store import mp3
from workbench.store.wav import write_wav

NAME = "fsk4"
VERSION = "1.5.0"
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
    "Measures a 4-level FSK key-up at 4800 symbols/s (M17, DMR, NXDN96): eyes, levels, M17 and DMR decode, decoded "
    "M17 voice and H(f)."
)
OPTIONS = (
    option(
        "protocol",
        "choice",
        "auto",
        "Which protocol's nominal levels to compare with. auto picks dmr when the decode finds DMR syncs, else m17 "
        "when it finds an M17 sync, else none. With dmr the M17 decode is skipped; with m17 or nxdn96 the DMR decode is.",
        choices=PROTOCOLS,
    ),
)
_PREAMBLE = "preamble mode (the key-up is a 2400 Hz tone)"
_FSK = "4fsk mode"
_VOICED = "an M17 sync was found, or a DMR voice decoder is set and the key-up has voice frames"
_VOICE = "the voice was decoded"
_DECODER = "a DMR voice decoder is set and the key-up has voice frames"
_DMR = "a DMR sync was found"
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
    "eye_open_rrc05": value("fraction", "Eye opening of the alpha 0.5 root-raised-cosine view.", _FSK),
    "matched_view": value(
        None,
        "The eye view the headline numbers (outer, inner, ratio, eye SNR, eye opening) come from: rrc0.5, or rrc0.2 "
        "(DMR's own receive filter) when the protocol is DMR.",
        _FSK,
    ),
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
    "voice_decoded": value(
        None,
        "True when the voice was decoded to audio and written: M17 by the workbench's Codec 2, DMR by the owner's own "
        "decoder (see voice_decoder).",
        _VOICED,
    ),
    "voice_reason": value(None, "The plain reason the voice was not decoded, or null when it was.", _VOICED),
    "voice_codec": value(
        "bit/s", "Rate of the voice's codec: Codec 2 3200 or 1600 on M17, 2450 (AMBE+2) on DMR.", _VOICE
    ),
    "voice_decoder": value(
        None,
        "The program name (the last part of argv[0]) of the DMR voice decoder that was run, success or not.",
        _DECODER,
    ),
    "voice_decoder_sha256": value(
        None,
        "SHA-256 of that program's file, so the result says what decoded it. Null when the file could not be read.",
        _DECODER,
    ),
    "voice_s": value("s", "Length of the decoded audio, the silence made up for missing frames included.", _VOICE),
    "voice_frames": value(
        "frames", "M17 stream frames, or DMR frames received (not erasures), the voice was decoded from.", _VOICE
    ),
    "voice_frames_missing": value(
        "frames",
        "M17 frame numbers absent between the first and last decoded one, or DMR erasure frames: silence in the audio.",
        _VOICE,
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
    "dmr_sync_found": value(None, "True when the DMR decoder found two or more SYNC patterns on one 30 ms slot grid."),
    "dmr_sync": value(None, "The SYNC family: MS sourced, BS sourced, TDMA direct slot 1 or slot 2.", _DMR),
    "dmr_colour_code": value(None, "The most common colour code over the slot types and EMBs (0-15).", _DMR),
    "dmr_colour_codes_seen": value(None, "How many different colour codes were read: 1 on a healthy over.", _DMR),
    "dmr_bursts": value("bursts", "DMR bursts decoded.", _DMR),
    "dmr_bursts_expected": value("bursts", "Bursts the burst period would give over the analysed time.", _DMR),
    "dmr_burst_share": value(
        "fraction", "Bursts decoded over bursts expected (under 0.95 is lost speech at a receiver).", _DMR
    ),
    "dmr_superframes": value("superframes", "Voice superframes (burst A, the voice SYNC) found.", _DMR),
    "dmr_voice_bursts": value("bursts", "Voice bursts A to F decoded.", _DMR),
    "dmr_lc_headers": value("bursts", "Voice LC header bursts decoded.", _DMR),
    "dmr_terminators": value("bursts", "Terminator-with-LC bursts decoded.", _DMR),
    "dmr_csbk": value("bursts", "CSBK bursts decoded.", _DMR),
    "dmr_idle": value("bursts", "Idle bursts decoded.", _DMR),
    "dmr_pi_headers": value("bursts", "PI header bursts decoded.", _DMR),
    "dmr_data_other": value("bursts", "Data bursts of any other Data Type.", _DMR),
    "dmr_burst_period_ms": value("ms", "Median spacing of the decoded bursts: 60 in direct mode, 30 continuous.", _DMR),
    "dmr_continuous": value(None, "True when the bursts come every 30 ms (the carrier stays up between them).", _DMR),
    "dmr_on_air_share": value(
        "fraction", "Share of the key-up with the carrier above the burst power threshold.", _DMR
    ),
    "dmr_call": value(None, "group or private, from the LC; null when no LC was read or it is another kind.", _DMR),
    "dmr_src": value(None, "The source ID (24 bits) from the LC, or null.", _DMR),
    "dmr_dst": value(None, "The destination ID (talkgroup or private ID) from the LC, or null.", _DMR),
    "dmr_lc_from": value(
        None, "Where the LC came from: header, terminator or embedded; null when none was read.", _DMR
    ),
    "dmr_lc_ok": value(
        None, "True when a header or terminator passed its Reed-Solomon check; null with no such burst.", _DMR
    ),
    "dmr_embedded_lc_ok": value("blocks", "Embedded LCs (bursts B to E of a superframe) whose checksum passed.", _DMR),
    "dmr_embedded_lc_blocks": value("blocks", "Embedded LCs that were complete (B to E all decoded).", _DMR),
    "dmr_service_options": value(None, "The LC's service options octet as an integer, or null.", _DMR),
    "dmr_privacy": value(None, "True when the LC's privacy bit is set, or null with no LC.", _DMR),
    "dmr_voice_frames": value(
        "frames",
        "72-bit AMBE+2 frames in the key-up's frames file (three per voice burst), erasures included. The workbench "
        "does not decode them itself: with a DMR voice decoder set in the config it hands the file to it (voice_*).",
        _DMR,
    ),
    "ber_est": value(
        "fraction",
        "Lower-bound bit error rate over the decoded frames (null when none). On DMR it counts only the bits the "
        "public spec protects: SYNC, slot type, BPTC, EMB, embedded LC and a Null burst F, never the vocoder bits.",
    ),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers (bursts on DMR)."),
    "protocol": value(
        None,
        "The protocol compared with: the project's option, or dmr or m17 when auto found a sync of that kind; else null.",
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
    return _ANALYSER.gate(audio)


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


def _decode(full: np.ndarray, analysed_s: float, search: bool = True) -> tuple[dict, dict]:
    """The M17 decode's values. With `search` False (a DMR key-up, or protocol dmr) nothing is searched for."""
    if search:
        result = m17.inspect(signal.resample_poly(full, 1, 4).astype(np.float32), dsp.IN_RATE)
    else:
        result = {"profile": "M17", "inferred": True, "sync_found": False, "frames": []}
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


def _voiced(
    pcm: np.ndarray,
    slots: list[bytes | None],
    rate: int,
    counts: tuple[int, int, int],
    n: int | None,
    voice_dir: Path | None,
    capped: bool,
) -> tuple[dict, list[str]]:
    """The values and notes of decoded audio, whoever decoded it: the readings, the flags, the 8 kHz WAV
    (`voice_dir/k{n:02d}-voice.wav`, when both are given) and its MP3. `counts` is (frames, missing, skipped);
    `rate` is the codec's, and only 3200 gives the Codec 2-only readings."""
    frames, missing, skipped = counts
    read = voice_levels.measure(pcm, slots, rate)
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
        "voice_codec": rate,
        "voice_frames": frames,
        "voice_frames_missing": missing,
        "voice_frames_skipped": skipped,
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
    notes = frame_notes(frames, missing, skipped, capped)
    sentence = voice_levels.hint(read, marks)
    if sentence:
        notes.append(sentence)
    if mp3_note:
        notes.append(mp3_note)
    return values, notes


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
        return _voiced(pcm, plan.slots, plan.rate, (plan.frames, plan.missing, plan.skipped), n, voice_dir, capped)
    except Exception as error:  # noqa: BLE001
        return {"voice_decoded": False, "voice_reason": f"The voice could not be decoded: {_one_line(error)}"}, []


def _dmr_voice(
    setting: dict, frames_file: Path, n: int, voice_dir: Path | None, capped: bool
) -> tuple[dict, list[str]]:
    """Hand a DMR key-up's frames file to the owner's decoder and read what it wrote like M17's voice (the shared
    hook, `analysis/voice_hook.py`). Every failure is `voice_decoded` false with a plain reason and a note, and never
    costs the key-up its other results."""
    from workbench.analysis import voice_hook

    return voice_hook.decode("dmr", setting, frames_file, n, voice_dir, capped)


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return " ".join(lines[-1].split())[:200] if lines else ""


def _response(full: np.ndarray, reliable: bool = True, alpha: float = 0.5) -> tuple[dict, list[dict]]:
    fr, h, coh, ref = dsp.dd_response(full, alpha)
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


CLOCK_REASONS = ("no 4800 Bd symbol clock", "4800 Bd clock line too weak")
BURST_RAMP_S = 0.0015  # the PA ramp (ETSI TS 102 361-1 10.2.3.1.1) is not part of a burst's symbols
HF_BURST_NOTE = "H(f) is not measured on TDMA bursts: it needs a continuous signal."
DMR_VIEW_NOTE = (
    "Eyes and levels are measured over the 132 symbols of each burst; the gaps between bursts are left out. The "
    "headline view is RRC alpha 0.2 (DMR's receive filter)."
)
NO_SYNC_BURSTS_NOTE = (
    "The key-up comes in bursts but no DMR SYNC was found, so its eyes are measured over the power envelope (the "
    "burst ramps trimmed) rather than over decoded symbols."
)
FRAMES_LAYOUT = (
    "10-byte records, one per 20 ms AMBE+2 frame: a status byte (0 received, 1 erasure: the burst was missing and "
    "the payload is zero) then the frame's 72 bits, MSB first, in burst order (bits 0-107 then 156-263 of each voice "
    "burst, cut into three frames); no vocoder FEC or de-interleave is applied."
)
ERASURE = b"\x01" + bytes(9)
CONTINUOUS_NOTE = (
    "No DMR voice frames file was written: on a continuous key-up (a burst every 30 ms) the bursts of two logical "
    "channels can interleave, so one voice stream cannot be told from the other."
)


def voice_frames(found: dict) -> dict | None:
    """The key-up's AMBE+2 frames file: `{"data": bytes, "frames", "erasures", "t0", "slot"}`, or None without voice
    bursts. Every voice burst gives three 72-bit frames; a burst missing from its superframe, or a whole superframe
    missing between two found ones, is erasures, so the time stays right. No vocoder FEC or de-interleave is done.
    A continuous key-up (30 ms bursts) gets none: see `CONTINUOUS_NOTE`."""
    if found["period_symbols"] == dmr.SLOT_SYMBOLS:
        return None
    superframes: dict[int, dict[str, dict]] = {}
    for burst in found["bursts"]:
        if burst["kind"] == "voice":
            superframes.setdefault(burst["sf"], {})[burst["letter"]] = burst
    if not superframes:
        return None
    superframe_s = 6 * found["period_symbols"] / dsp.BAUD
    out = bytearray()
    previous = None
    for sf in sorted(superframes):
        got = superframes[sf]
        start = got["A"]["start"]
        if previous is not None:  # whole superframes whose A was not found
            missing = max(round((start - previous) / dsp.F4 / superframe_s) - 1, 0)
            out += ERASURE * 18 * missing
        previous = start
        for letter in "ABCDEF":
            burst = got.get(letter)
            if burst is None:
                out += ERASURE * 3
                continue
            packed = np.packbits(burst["vocoder"]).tobytes()  # 216 bits, MSB first: 27 bytes
            for i in range(3):
                out += b"\x00" + packed[9 * i : 9 * i + 9]
    first = superframes[min(superframes)]["A"]
    sync = first["sync"] or ""
    return {
        "data": bytes(out),
        "frames": len(out) // 10,
        "erasures": sum(1 for i in range(0, len(out), 10) if out[i] == 1),
        "t0": first["start"] / dsp.F4,
        "slot": 1 if sync.startswith("dm1") else 2 if sync.startswith("dm2") else None,
    }


def write_frames(voice: dict, n: int, folder: Path) -> None:
    """Write `{n}.frames` and `{n}.json` (format `dmr-ambe72-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "dmr-ambe72-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "slot": voice["slot"],
        "layout": FRAMES_LAYOUT,
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


def _dmr_values(found: dict, analysed_s: float, on_air: float, frames: dict | None) -> tuple[dict, list[str]]:
    """The `dmr_*` values from a decode with SYNCs, and the notes."""
    bursts = found["bursts"]
    by_type = [b["data_type"] for b in bursts if b["kind"] == "data"]
    period_s = found["period_symbols"] / dsp.BAUD
    expected = max(int(analysed_s / period_s), len(bursts))  # never fewer than were found
    gaps = np.diff(np.array([b["start"] for b in bursts], float)) / dsp.F4
    gaps = gaps[(gaps > 0) & (gaps < 1.5 * period_s)]
    lc = found["lc"]
    family = Counter(dmr.SYNC_LABEL[b["sync"]] for b in bursts if b["sync"])
    values = {
        "dmr_sync_found": True,
        "dmr_sync": family.most_common(1)[0][0],
        "dmr_colour_code": found["cc"],
        "dmr_colour_codes_seen": found["ccs_seen"],
        "dmr_bursts": len(bursts),
        "dmr_bursts_expected": expected,
        "dmr_burst_share": _clean(len(bursts) / expected, 3) if expected else None,
        "dmr_superframes": sum(1 for b in bursts if b["kind"] == "voice" and b["letter"] == "A"),
        "dmr_voice_bursts": sum(1 for b in bursts if b["kind"] == "voice"),
        "dmr_lc_headers": by_type.count(1),
        "dmr_terminators": by_type.count(2),
        "dmr_csbk": by_type.count(3),
        "dmr_idle": by_type.count(9),
        "dmr_pi_headers": by_type.count(0),
        "dmr_data_other": sum(1 for t in by_type if t not in (0, 1, 2, 3, 9)),
        "dmr_burst_period_ms": _clean(float(np.median(gaps)) * 1000, 1) if len(gaps) else None,
        "dmr_continuous": found["period_symbols"] == dmr.SLOT_SYMBOLS,
        "dmr_on_air_share": _clean(on_air, 3),
        "dmr_call": lc["call"] if lc else None,
        "dmr_src": lc["src"] if lc else None,
        "dmr_dst": lc["dst"] if lc else None,
        "dmr_lc_from": found["lc_from"],
        "dmr_lc_ok": found["lc_ok"],
        "dmr_embedded_lc_ok": found["embedded_ok"],
        "dmr_embedded_lc_blocks": found["embedded_blocks"],
        "dmr_service_options": lc["options"] if lc else None,
        "dmr_privacy": lc["privacy"] if lc else None,
        "dmr_voice_frames": frames["frames"] if frames else 0,
    }
    notes = list(found["notes"])
    if found["ccs_seen"] > 1:
        notes.append(f"{found['ccs_seen']} different colour codes were read in this key-up.")
    return values, notes


class Fsk4Analyser:
    """Shared four-level FSK measurements, with the legacy FSK4 dispatch for this checkpoint."""

    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS

    def select_clocks(self, audio: KeyAudio) -> tuple[Skipped | None, list[tuple[float, float]], int]:
        """Check the capped span before passing it to the mode's clock gate."""
        x = audio.core_freq[: int(MAX_ANALYSED_S * audio.rate)]
        if len(x) < MIN_S * audio.rate:
            return Skipped(f"too short ({len(x) / audio.rate:.2f} s)"), [], len(x)
        skipped, candidates = self.clock_candidates(x, audio.rate)
        return skipped, candidates, len(x)

    def clock_candidates(self, x: np.ndarray, sample_rate: int) -> tuple[Skipped | None, list[tuple[float, float]]]:
        """Default 4,800 Bd gate. Keep the rejected reading for legacy DMR burst recovery."""
        rate, line = dsp.sym_rate(x, sample_rate)
        candidates = [(rate, line)]
        if abs(rate - dsp.BAUD) > RATE_TOLERANCE_HZ:
            return Skipped(f"no 4800 Bd symbol clock (strongest line {rate:.0f} Hz)"), candidates
        if line < MIN_LINE:
            return Skipped(f"4800 Bd clock line too weak ({line:.0f} x the median, needs {MIN_LINE:.0f})"), candidates
        return None, candidates

    def gate(self, audio: KeyAudio) -> tuple[Skipped | None, float, float, int]:
        skipped, candidates, n_cap = self.select_clocks(audio)
        rate, line = candidates[0] if candidates else (0.0, 0.0)
        return skipped, rate, line, n_cap

    @staticmethod
    def capped_baseband(audio: KeyAudio, n_cap: int) -> tuple[np.ndarray, float, bool]:
        capped = n_cap < len(audio.core_freq) or audio.truncated_s is not None
        bb = audio.bb[audio.a0 : audio.a0 + min(n_cap + 1, audio.a1 - audio.a0)]
        return bb, len(bb) / audio.rate, capped

    @staticmethod
    def discriminator(bb: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
        offset, full = dsp.front_end(bb)
        return offset, full, full[dsp.TRIM : -dsp.TRIM]

    @staticmethod
    def fit_matched_eye(core: np.ndarray, taps: np.ndarray, *, sps: int = dsp.SPS):
        """A mode's matched eye, whose clock slope is used to look for frame sync."""
        try:
            return dsp.eye(core, None, taps=taps, sps=sps)
        except ValueError:
            return None

    @staticmethod
    def fit_synced_views(core, matched_view, name, *, sps=dsp.SPS):
        slope = matched_view[0]["slope"]
        return {"raw": dsp.eye(core, None, slope, sps=sps), name: matched_view}

    @staticmethod
    def fit_rrc_views(
        discriminator: np.ndarray,
        headline_alpha: float,
        say: Callable[[float], None],
        *,
        instants: np.ndarray | None = None,
        keep: np.ndarray | None = None,
    ):
        made = {}
        slope = None  # the headline fit finds the clock drift and the other views follow it
        order = sorted(VIEWS, key=lambda view: view[1] != headline_alpha)
        for step, (name, alpha) in enumerate(order):
            if instants is not None:
                search = 0 if alpha == headline_alpha else 4
                made[name] = dsp.eye(discriminator, alpha, instants=instants, search=search)
            else:
                made[name] = dsp.eye(discriminator, alpha, slope, keep=keep)
                slope = made[name][0]["slope"] if slope is None else slope
            say(0.1 + 0.15 * (step + 1))
        return {name: made[name] for name, _ in VIEWS}

    @staticmethod
    def clock_values(rate, line, offset, matched, analysed_s, *, rate_digits=2) -> dict:
        return {
            "symbol_rate_hz": _clean(rate, rate_digits),
            "symbol_line": _clean(line, 1),
            "carrier_offset_hz": _clean(offset, 1),
            "symbols": matched["symbols"],
            "analysed_s": _clean(analysed_s, 3),
        }

    @staticmethod
    def eye_values(matched: dict, raw: dict) -> dict:
        return {
            "outer_hz": _clean(matched["outer_hz"], 1),
            "inner_hz": _clean(matched["inner_hz"], 1),
            "ratio": _clean(matched["ratio"], 4),
            "eye_snr_db": _clean(matched["eye_snr_db"], 1),
            "eye_open": _clean(matched["eye_open"], 3),
            "eye_open_raw": _clean(raw["eye_open"], 3),
        }

    @staticmethod
    def capture_notes(capped: bool, near_gap: bool, *, clock_rate: float | None = None) -> list[str]:
        notes = []
        if capped:
            notes.append(f"Only the first {MAX_ANALYSED_S:g} s of the key-up was analysed.")
        if near_gap:
            notes.append(GAP_NOTE)
        if clock_rate is not None and abs(clock_rate - dsp.BAUD) > 0.1:
            notes.append(
                f"The symbol clock reads {clock_rate:.2f} Hz, not 4800: the transmitter or the dongle clock is off."
            )
        return notes

    @staticmethod
    def add_reliability(values: dict, notes: list[str], matched: dict) -> None:
        reliable, reason = reliability(matched["eye_snr_db"])
        values.update(decisions_reliable=reliable, decisions_reason=reason)
        if reason:
            notes.append(reason)

    @staticmethod
    def add_nominal(values: dict, nominal: tuple[float, float]) -> None:
        values["nominal_outer_hz"], values["nominal_inner_hz"] = nominal

    @staticmethod
    def compare_nominal(values: dict, readings: dict) -> None:
        if values.get("decisions_reliable") is False:
            return
        for level in ("outer", "inner"):
            hz = f"{level}_hz"
            if hz in readings:
                values[f"{level}_vs_nominal_pct"] = _clean((readings[hz] / values[f"nominal_{hz}"] - 1) * 100, 1)

    @staticmethod
    def render_views(
        views: dict, radius: float, *, sps: int = dsp.SPS, phase_column: bool = False
    ) -> tuple[dict, list]:
        columns = [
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
        ]
        if phase_column:
            columns.append("phase")
        rows, density = [], []
        for name, (info, filtered, _) in views.items():
            density.append(
                {
                    "name": name,
                    "x0": -1.0,
                    "dx": 1 / dsp.SPS,  # displayed axis spacing stays fixed, including for NXDN48
                    "y0": -radius,
                    "dy": 2 * radius / dsp.DENSITY_ROWS,
                    "counts": dsp.eye_density(filtered, info["instants"], radius, sps),
                }
            )
            row = [
                name,
                _clean(info["outer_hz"], 1),
                _clean(info["inner_hz"], 1),
                _clean(info["ratio"], 4),
                _clean(info["eye_snr_db"], 1),
                _clean(info["eye_open"], 3),
                *(_clean(v, 1) for v in info["levels_hz"]),
            ]
            if phase_column:
                row.append(info["phase"])
            rows.append(row)
        return {"columns": columns, "rows": rows}, density

    @staticmethod
    def histogram(symbols: np.ndarray, radius: float) -> dict:
        centres, counts = dsp.histogram(symbols, radius)
        return {"name": "histogram", "unit": "symbols", "x_unit": "Hz", "x": centres, "y": counts}

    def result(self, values, series, table, density, notes) -> dict:
        return make_result(
            self.name,
            self.version,
            self.sha256,
            self.scope,
            values=values,
            units={key: unit for key, unit in self.units.items() if key in values},
            series=series,
            table=table,
            density=density,
            notes=notes,
        )

    def finish_synced(self, views, symbols, values, notes, say, *, sps: int = dsp.SPS) -> dict:
        radius = dsp.view_radius(views["raw"][0]["levels_hz"])
        table, density = self.render_views(views, radius, sps=sps)
        series = [self.histogram(symbols, radius)]
        say(1.0)
        return self.result(values, series, table, density, notes)

    def run(
        self,
        audio: KeyAudio,
        *,
        near_gap: bool = False,
        protocol: str = "auto",
        progress=None,
        n: int | None = None,
        voice_dir: Path | None = None,
        dmr_dir: Path | None = None,
        dmr_decoder: dict | None = None,
    ) -> dict | Skipped:
        say = progress or (lambda frac: None)
        skipped, rate, line, n_cap = self.gate(audio)
        wants_dmr = protocol in ("auto", "dmr")
        if skipped is not None and not (
            wants_dmr and n_cap >= MIN_S * audio.rate and skipped.reason.startswith(CLOCK_REASONS)
        ):
            return skipped
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        mask, on_air, bursty = dsp.burst_mask(bb)
        if skipped is not None and not bursty:
            return skipped  # the DMR pass is for bursts: a continuous key-up that fails the clock test is not 4FSK
        say(0.0)
        offset, full, core = self.discriminator(bb)
        found = None
        if wants_dmr:
            tried = dmr.inspect(full)
            if sum(1 for b in tried["bursts"] if b["sync"]) >= 2:
                found = tried
        if skipped is not None:
            if found is None:
                return skipped
            line = dsp.sym_rate(np.where(mask[:n_cap], audio.core_freq[:n_cap], 0.0), audio.rate)[1]  # the gaps zeroed
        dmr_mode = protocol == "dmr" or (protocol == "auto" and found is not None)
        say(0.1)
        keep = None
        if dmr_mode and found is None and bursty:
            up = np.repeat(dsp.erode(mask, round(BURST_RAMP_S * dsp.IN_RATE)), dsp.F4 // dsp.IN_RATE)
            keep = np.zeros(len(full), bool)
            keep[: len(up)] = up[: len(full)]
            keep = keep[dsp.TRIM : -dsp.TRIM]
        instants = found["instants"] if found is not None else None
        views = self.fit_rrc_views(
            full if instants is not None else core, 0.2 if dmr_mode else 0.5, say, instants=instants, keep=keep
        )
        headline = "rrc0.2" if dmr_mode else "rrc0.5"
        matched, _, symbols = views[headline]
        share = dsp.inner_share(symbols)
        tone = False if found is not None else _is_tone(core)
        preamble = tone or (
            share < PREAMBLE_SHARE and found is None
        )  # a clean tone is a preamble even if the eye is closed
        if found is not None and found["rate_hz"]:
            rate = found[
                "rate_hz"
            ]  # from the SYNC train: exact to a few millihertz, and found where the clock line fails
        values: dict = {
            "mode": "preamble" if preamble else "4fsk",
        }
        clock = self.clock_values(rate, line, offset, matched, analysed_s, rate_digits=3 if found is not None else 2)
        values.update(
            symbol_rate_hz=clock["symbol_rate_hz"],
            symbol_line=clock["symbol_line"],
            carrier_offset_hz=clock["carrier_offset_hz"],
            inner_share=_clean(share, 3),
            symbols=clock["symbols"],
            analysed_s=clock["analysed_s"],
        )
        density = None
        table = None
        notes = self.capture_notes(capped, near_gap, clock_rate=rate)
        if preamble and not tone:
            return Skipped(TWO_LEVEL)
        view_radius = dsp.view_radius(views["raw"][0]["levels_hz"])
        if preamble:
            tone = dsp.preamble_levels(core)
            values.update(
                preamble_raw_peak_hz=_clean(tone["raw_peak_hz"], 1),
                preamble_raw_rms_hz=_clean(tone["raw_rms_hz"], 1),
                preamble_matched_hz=_clean(tone["matched_hz"], 1),
                outer_hz=_clean(tone["matched_hz"], 1),
            )
            notes.append(PREAMBLE_NOTE)
        else:
            values.update(self.eye_values(matched, views["raw"][0]))
            values.update(
                eye_open_rrc02=_clean(views["rrc0.2"][0]["eye_open"], 3),
                eye_open_rrc05=_clean(views["rrc0.5"][0]["eye_open"], 3),
                matched_view=headline,
            )
            self.add_reliability(values, notes, matched)
            table, density = self.render_views(views, view_radius, phase_column=True)
            if found is not None:
                notes.append(DMR_VIEW_NOTE)
            elif keep is not None:
                notes.append(NO_SYNC_BURSTS_NOTE)
        say(0.6)
        decoded, m17_found = _decode(full, analysed_s, search=not dmr_mode)
        values.update(decoded)
        if wants_dmr:
            values["dmr_sync_found"] = found is not None
        if found is not None:
            frames = voice_frames(found)
            dmr_values, dmr_notes = _dmr_values(found, analysed_s, on_air, frames)
            values.update(dmr_values)
            notes.extend(dmr_notes)
            if frames is None and found["period_symbols"] == dmr.SLOT_SYMBOLS and values["dmr_voice_bursts"]:
                notes.append(CONTINUOUS_NOTE)
            errors, bits, counted = found["ber"]
            values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
            if frames is not None and dmr_dir is not None and n:
                write_frames(frames, n, dmr_dir)
                if dmr_decoder:
                    voice_values, voice_notes = _dmr_voice(dmr_decoder, dmr_dir / f"{n}.frames", n, voice_dir, capped)
                    values.update(voice_values)
                    notes.extend(voice_notes)
        say(0.7)
        if values["m17_sync_found"]:
            voice_values, voice_notes = _voice(m17_found, n, voice_dir, capped)
            values.update(voice_values)
            notes.extend(voice_notes)
        say(0.8)
        if found is not None:
            share_found = values["dmr_burst_share"]
            if values["ber_est"] is not None:
                if share_found is None or share_found < 0.8:
                    notes.append(
                        f"BER covers {values['ber_frames']} of about {values['dmr_bursts_expected']} bursts; the true "
                        "rate is higher."
                    )
                elif values["ber_bits"] < 2000:
                    notes.append(f"BER covers only {values['ber_bits']} bits, so the rate is coarse.")
        elif values["ber_est"] is not None and (
            values["m17_frames"] < 0.8 * values["m17_frames_expected"] or values["ber_bits"] < 2000
        ):
            notes.append(
                f"BER covers {values['ber_frames']} of {values['m17_frames_expected']} frames; the true rate is higher."
            )
        if protocol in NOMINAL:
            resolved = protocol
        else:
            resolved = "dmr" if found is not None else ("m17" if values["m17_sync_found"] else None)
        values["protocol"] = resolved
        if resolved is None:
            notes.append(PREAMBLE_NO_PROTOCOL_NOTE if preamble else NO_PROTOCOL_NOTE)
        else:
            self.add_nominal(values, NOMINAL[resolved])
            # The historical FSK4 comparison uses the rounded readings reported in the result.
            self.compare_nominal(values, values)
        series = [self.histogram(symbols, view_radius)]
        if not preamble and len(core) >= H_MIN_S * dsp.F4:
            if bursty and dmr_mode:
                notes.append(HF_BURST_NOTE)
            else:
                response_values, response_series = _response(
                    full, values["decisions_reliable"], 0.2 if dmr_mode else 0.5
                )
                values.update(response_values)
                series = [*response_series, *series]
                notes.append(HF_NOTE)
        say(1.0)
        return self.result(values, series, table, density, notes)


_ANALYSER = Fsk4Analyser()


def run(
    audio: KeyAudio,
    *,
    near_gap: bool = False,
    protocol: str = "auto",
    progress=None,
    n: int | None = None,
    voice_dir: Path | None = None,
    dmr_dir: Path | None = None,
    dmr_decoder: dict | None = None,
) -> dict | Skipped:
    """Gate the key-up, then measure it. Returns `Skipped` (no result) or the result.

    `dmr_dir` is where a DMR key-up's frames file goes (`{n}.frames` and `{n}.json`); None writes nothing.
    `dmr_decoder` is the config's `decoders.dmr` (`{"argv", "timeout_s"}`): when it is set and a frames file was
    written, the owner's program decodes the voice from it."""
    return _ANALYSER.run(
        audio,
        near_gap=near_gap,
        protocol=protocol,
        progress=progress,
        n=n,
        voice_dir=voice_dir,
        dmr_dir=dmr_dir,
        dmr_decoder=dmr_decoder,
    )
