"""Dedicated M17 key-up analyser. See m17.md."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis import digital_options, voice_hook
from workbench.analysis.builtins import fsk4
from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Fsk4Analyser, Skipped, _clean
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.dsp import codec2, m17
from workbench.dsp import fsk4 as dsp

NAME = "m17"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures an M17 key-up: eye, levels, frames, callsigns, BER and decoded voice."
OPTIONS = digital_options.OPTIONS
NOMINAL = (2400.0, 800.0)
NO_SYNC = "no M17 frame sync"
_VOICED = "an M17 sync was found"
_VOICE = voice_hook.VOICE
VALUES = {
    "sync": SYNC_VALUE,
    **fsk4.VALUES,
    "analysed_s": digital_options.ANALYSED_S,
    **fsk4.NOMINAL_VALUES,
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
    "voice_decoded": value(None, "True when the voice was decoded to audio.", _VOICED),
    "voice_reason": value(None, "The plain reason the voice was not decoded, or null when it was.", _VOICED),
    "voice_codec": value("bit/s", "Codec 2 rate: 3200 or 1600.", _VOICE),
    "voice_t0_s": voice_hook.VOICE_ORIGIN,
    "voice_s": value("s", "Length of the decoded audio, the silence made up for missing frames included.", _VOICE),
    "voice_frames": value("frames", "M17 stream frames the voice was decoded from.", _VOICE),
    "voice_frames_missing": value(
        "frames",
        "M17 frame numbers absent between the first and last decoded one,: silence in the audio.",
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
        None, "The decoded voice's WAV (8 kHz mono) in the revision folder, e.g. m17/k03-voice.wav.", _VOICE
    ),
    "voice_mp3_file": value(
        None,
        "The decoded voice's MP3 (mono, 16 kHz, 24 kbit/s) in the revision folder, e.g. m17/k03-voice.mp3. Null when "
        "the MP3 encoder is unavailable or failed (a note says which); the WAV is always written.",
        _VOICE,
    ),
    "ber_est": value("fraction", "Lower-bound bit error rate over the decoded frames (null when none)."),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers."),
}
UNITS = units(VALUES)


def _decode(full: np.ndarray, analysed_s: float) -> tuple[dict, dict]:
    """Read the M17 frame fields and BER estimate."""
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


def _voice(
    result: dict, n: int | None, voice_dir: Path | None, capped: bool, *, keyup_t0_s: float, max_analysed_s: float
) -> tuple[dict, list[str]]:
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
        first_slot = plan.slot_times_s[0]
        return voice_hook.measure_voice(
            pcm,
            plan.slots,
            plan.rate,
            (plan.frames, plan.missing, plan.skipped),
            n,
            voice_dir,
            capped,
            voice_t0_s=None if first_slot is None else keyup_t0_s + first_slot,
            max_analysed_s=max_analysed_s,
        )
    except Exception as error:  # noqa: BLE001
        return {
            "voice_decoded": False,
            "voice_reason": f"The voice could not be decoded: {voice_hook.one_line(error)}",
        }, []


class M17Analyser(Fsk4Analyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS

    def run(
        self,
        audio: KeyAudio,
        *,
        near_gap: bool = False,
        expect: bool = False,
        progress=None,
        n: int | None = None,
        voice_dir: Path | None = None,
    ) -> dict | Skipped:
        say = progress or (lambda frac: None)
        skipped, rate, line, n_cap = self.gate(audio, expect=expect)
        if skipped is not None:
            if not expect:
                return skipped
            if n_cap < fsk4.MIN_CLOCK_S * audio.rate:
                return self.short_diagnostic(skipped, n_cap, audio, near_gap, say)
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        say(0.0)
        offset, full, core = self.discriminator(bb)
        # M17 searches the discriminator independently of the eye fit, so automatic misses can stop here.
        searched = len(full) >= 0.04 * dsp.F4
        decoded, found = _decode(full, analysed_s) if searched else ({"m17_sync_found": False}, None)
        synced = decoded["m17_sync_found"]
        if not expect and not synced:
            return Skipped(NO_SYNC)
        evidence = {"m17_sync_found": synced}
        if searched:
            evidence.update(
                m17_frames=decoded["m17_frames"],
                m17_frames_expected=decoded["m17_frames_expected"],
                m17_lsf_frames=decoded["m17_lsf_frames"],
                m17_stream_frames=decoded["m17_stream_frames"],
                m17_packet_frames=decoded["m17_packet_frames"],
                m17_eot=decoded["m17_eot"],
            )
        sync_note = (
            "M17 frame sync was found."
            if synced
            else "No M17 frame sync was found."
            if searched
            else "The signal was too short to search for M17 frame sync."
        )
        eye = self.measure_eye(
            full, core, offset, rate, line, analysed_s, capped, near_gap, say, expect=expect and not synced
        )
        if isinstance(eye, Skipped):
            if not expect:
                return eye
            values = self.diagnostic_clock(rate, line, offset, analysed_s) | evidence | {"protocol": NAME}
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend([eye.reason, *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say, sync=synced)
        values, notes = eye.values, eye.notes
        values.update(decoded if synced else evidence | {"sync": False})
        if not synced or skipped is not None:
            notes.extend(self.diagnostic_notes(skipped, sync_note))
        say(0.7)
        if synced:
            voice_values, voice_notes = _voice(
                found,
                n,
                voice_dir,
                capped,
                keyup_t0_s=audio.t0 + audio.a0 / audio.rate,
                max_analysed_s=self.max_analysed_s,
            )
            values.update(voice_values)
            notes.extend(voice_notes)
        say(0.8)
        if values.get("ber_est") is not None and (
            values["m17_frames"] < 0.8 * values["m17_frames_expected"] or values["ber_bits"] < 2000
        ):
            notes.append(
                f"BER covers {values['ber_frames']} of {values['m17_frames_expected']} frames; the true rate is higher."
            )
        values["protocol"] = NAME
        self.add_nominal(values, NOMINAL)
        self.compare_nominal(values, values)
        return self.finish_eye(eye, full, core, say)


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    expect: bool = False,
    progress=None,
    n: int | None = None,
    voice_dir: Path | None = None,
) -> dict | Skipped:
    """Measure an M17 key-up and optionally write its decoded voice."""
    return M17Analyser(max_analysed_s).run(
        audio, near_gap=near_gap, expect=expect, progress=progress, n=n, voice_dir=voice_dir
    )
