"""Dedicated M17 key-up analyser. See m17.md."""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

from workbench.analysis import digital_options, framed_voice, voice_hook
from workbench.analysis.builtins import fsk4
from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Fsk4Analyser, Skipped, _clean
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.analysis.transmissions import TransmissionCandidate
from workbench.dsp import codec2, m17
from workbench.dsp import fsk4 as dsp
from workbench.dsp import voice as voice_levels

NAME = "m17"
VERSION = "1.2.0"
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
    **fsk4.SHARED_VALUES,
    "analysed_s": digital_options.ANALYSED_S,
    **fsk4.NOMINAL_VALUES,
    "m17_sync_found": value(None, "True when the M17 decoder found a sync word."),
    "m17_frames": value("frames", "M17 frames decoded."),
    "m17_lsf_frames": value(None, "Link setup frames among them."),
    "m17_stream_frames": value(None, "Stream frames among them."),
    "m17_packet_frames": value(None, "Packet frames among them."),
    "m17_eot": value(None, "True when an end-of-transmission frame was seen."),
    "m17_frames_expected": value("slots", "Elapsed 40 ms slots including any preamble."),
    "m17_stream_missing": value(
        "frames", "Missing stream numbers confirmed by the elapsed slots between decoded frames."
    ),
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
    "ber_timing": value(
        None,
        "`eye` when the BER's errors were counted at each frame's most open eye (m17 1.2.0 on). Absent on an older "
        "result, whose errors are those of each frame's best-decoding sample phase and read a little low.",
    ),
}
UNITS = units(VALUES)


def _frame_values(result: dict, duration: float) -> dict:
    """Read the primary stream's M17 fields and BER estimate."""
    frames = result["frames"]
    kinds = [frame["kind"] for frame in frames]
    first = next((frame for frame in frames if frame["kind"] == "LSF"), None)
    lich = (result.get("lich_lsf") or [None])[0]
    ber, bits, counted = dsp.ber_estimate(frames)
    stream = [frame for frame in frames if frame["kind"] == "stream"]
    missing = sum(
        round((b["time_s"] - a["time_s"]) / m17.FRAME_S) - 1
        for a, b in itertools.pairwise(stream)
        if m17.same_stream(a, b)
    )
    values = {
        "m17_sync_found": bool(result["sync_found"]),
        "m17_frames": len(frames),
        "m17_lsf_frames": kinds.count("LSF"),
        "m17_stream_frames": kinds.count("stream"),
        "m17_packet_frames": kinds.count("packet"),
        "m17_eot": "EOT" in kinds,
        "m17_frames_expected": int(duration / m17.FRAME_S),
        "m17_stream_missing": missing,
        "m17_src": first.get("source") if first else None,
        "m17_dst": first.get("destination") if first else None,
        "m17_lsf_crc_ok": bool(first.get("crc_ok")) if first else None,
        "m17_type_hex": first.get("type_hex") if first else None,
        "m17_lich_src": lich.get("source") if lich else None,
        "m17_lich_dst": lich.get("destination") if lich else None,
        "ber_est": _clean(ber, 5),
        "ber_bits": bits,
        "ber_frames": counted,
        "ber_timing": "eye" if ber is not None else None,
    }
    return values


def _position_voice(pcm: np.ndarray, plan: m17.VoicePlan, analysed_s: float) -> np.ndarray:
    """Place each decoded block at its retained slot time, filling gaps with silence."""
    first = plan.slot_times_s[0]
    if first is None:
        return pcm
    rate = voice_levels.RATE
    width = codec2.FRAME_SIZES[plan.rate][0]
    starts = [round(at * rate) - round(first * rate) for at in plan.slot_times_s]
    length = min(max(starts) + width, round(analysed_s * rate) - round(first * rate))
    placed = np.zeros(max(0, length), dtype=pcm.dtype)
    for index, start in enumerate(starts):
        count = min(width, length - start)
        if count > 0:
            placed[start : start + count] = pcm[index * width : index * width + count]
    return placed


def _voice(
    plan: m17.VoicePlan,
    n: int | None,
    voice_dir: Path | None,
    capped: bool,
    *,
    keyup_t0_s: float,
    max_analysed_s: float,
    analysed_s: float,
    timeline: framed_voice.ListenTimeline | None = None,
) -> tuple[dict, list[str]]:
    """Decode one stream, keeping the captured spacing of its Codec 2 slots."""
    try:
        if plan.reason:
            return {"voice_decoded": False, "voice_reason": plan.reason}, []
        ready, why = codec2.available()
        if not ready:
            return {"voice_decoded": False, "voice_reason": why}, []
        pcm = codec2.decode(plan.slots, plan.rate)
        playback = _position_voice(pcm, plan, analysed_s)
        first_slot = plan.slot_times_s[0]
        result = voice_hook.measure_voice(
            pcm,
            plan.slots,
            plan.rate,
            (plan.frames, plan.missing, plan.skipped),
            n,
            voice_dir,
            capped,
            voice_t0_s=None if first_slot is None else keyup_t0_s + first_slot,
            playback_pcm=playback,
            max_analysed_s=max_analysed_s,
        )
    except Exception as error:  # noqa: BLE001
        return {
            "voice_decoded": False,
            "voice_reason": f"The voice could not be decoded: {voice_hook.one_line(error)}",
        }, []
    if timeline is not None:
        timeline.place(
            pcm,
            codec2.FRAME_SIZES[plan.rate][0],
            ((at, slot is not None) for at, slot in zip(plan.slot_times_s, plan.slots, strict=True)),
        )
    return result


@dataclass
class Stream:
    candidate: TransmissionCandidate | None
    frame_result: dict
    offset: float
    full: np.ndarray
    core: np.ndarray
    rate: float | None
    line: float
    clock_skip: Skipped | None
    rf_bounds: tuple[float, float] | None = None

    @property
    def frames(self):
        return self.frame_result["frames"]

    @property
    def bounds(self):
        if self.rf_bounds is not None:
            return self.rf_bounds
        if not self.frames:
            return self.candidate.start / dsp.IN_RATE, self.candidate.stop / dsp.IN_RATE
        return self.frames[0]["time_s"], self.frames[-1]["time_s"] + m17.FRAME_S


def _continues(previous, current):
    if not previous.frames or not current.frames:
        return False
    last, first = previous.frames[-1], current.frames[0]
    if last["kind"] != "stream" or last.get("last") or first["kind"] != "stream":
        return False
    previous_setups = {f["raw_hex"] for f in previous.frames if f["kind"] == "LSF" and f.get("crc_ok")} | {
        f["raw_hex"] for f in previous.frame_result.get("lich_lsf", [])
    }
    current_setups = {f["raw_hex"] for f in current.frame_result.get("lich_lsf", [])}
    if previous_setups and current_setups and previous_setups.isdisjoint(current_setups):
        return False
    return m17.same_stream(last, first)


def _describe_stream(stream, plan):
    voice = None
    signals = [(f["time_s"], f["time_s"] + m17.FRAME_S) for f in stream.frames if f["kind"] != "stream"]
    signals.extend((at, at + m17.FRAME_S) for at in plan.non_voice_times_s)
    if plan.reason is None:
        first = plan.slot_times_s[0]
        stride = 2 if plan.rate == 3200 else 1
        voice = {
            "t0": first,
            "records": [
                (at - first, "received" if slot is not None else "lost")
                for at, slot in zip(plan.slot_times_s[::stride], plan.slots[::stride], strict=True)
            ],
        }
    return framed_voice.VoiceOver(stream, voice, plan.reason, signalling=signals, frame_s=m17.FRAME_S)


def _write_stream(folder, n, plan, stream):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.json").write_text(
        json.dumps(
            {
                "format": "m17-stream-v1",
                "frames": stream.frames,
                "lich_lsf": stream.frame_result.get("lich_lsf", []),
                "codec": plan.rate,
                "slot_t0_s": plan.slot_times_s,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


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
        if skipped is not None and n_cap < (fsk4.MIN_CLOCK_S if expect else fsk4.MIN_S) * audio.rate:
            return self.short_diagnostic(skipped, n_cap, audio, near_gap, say) if expect else skipped
        say(0.0)
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        streams = self.acquire(audio, n_cap, bb, expect=expect)
        plans = [(stream, m17.voice_plan(stream.frame_result)) for stream in streams]
        confirmed = [(stream, plan) for stream, plan in plans if stream.frames]
        primary = next((stream for stream, _ in confirmed if m17.has_voice(stream.frame_result)), None)
        if primary is None and confirmed:
            primary = confirmed[0][0]
        synced = primary is not None
        if not expect and not synced:
            return skipped or Skipped(NO_SYNC)
        if primary is None:
            offset, full, core = self.discriminator(bb)
        else:
            offset, full, core = primary.offset, primary.full, primary.core
            rate, line, skipped = primary.rate, primary.line, primary.clock_skip
        searched = len(full) >= m17.FRAME_S * dsp.F4
        duration = analysed_s
        if len(confirmed) > 1:
            lo, hi = primary.bounds
            duration = hi - lo
        decoded = _frame_values(primary.frame_result if synced else m17.frame_result([]), duration)
        origin = audio.t0 + audio.a0 / audio.rate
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
            result = self.diagnostic(values, notes, say, sync=synced)
            voice_map, _, _ = self.voice_results(plans, primary, origin, analysed_s, None, None, capped, decode=False)
            if voice_map["transmissions"]:
                result["voice_map"] = voice_map
            return result
        values, notes = eye.values, eye.notes
        values.update(decoded if synced else evidence | {"sync": False})
        if not synced or skipped is not None:
            notes.extend(self.diagnostic_notes(skipped, sync_note))
        say(0.7)
        voice_map, voice_values, voice_notes = self.voice_results(
            plans,
            primary,
            origin,
            analysed_s,
            n,
            voice_dir,
            capped,
        )
        values.update(voice_values)
        notes.extend(voice_notes)
        say(0.8)
        if values.get("ber_est") is not None and (
            values["m17_frames"] < 0.8 * values["m17_frames_expected"] or values["ber_bits"] < 2000
        ):
            notes.append(
                f"BER covers {values['ber_frames']} decoded frames in about {values['m17_frames_expected']} elapsed slots."
            )
        values["protocol"] = NAME
        self.add_nominal(values, NOMINAL)
        self.compare_nominal(values, values)
        eye.series.extend(voice_hook.playback_spectrogram(voice_dir, values, voice_map))
        result = self.finish_eye(eye, full, core, say)
        if voice_map["transmissions"]:
            result["voice_map"] = voice_map
        return result

    def acquire(self, audio, n_cap, bb, *, expect):
        candidates = audio.transmission_candidates(n_cap)
        streams = []
        count = len(bb)
        for candidate in candidates:
            context, _, _ = self.capped_baseband(audio, n_cap, candidate=candidate)
            streams.extend(
                self.acquire_region(audio, context, candidate.context_start, candidate=candidate, expect=expect)
            )
        if any(stream.frames for stream in streams):
            starts = [0, *(candidate.context_stop for candidate in candidates)]
            stops = [*(candidate.context_start for candidate in candidates), count]
            for start, stop in zip(starts, stops, strict=True):
                if stop - start >= m17.FRAME_S * audio.rate:
                    streams.extend(self.acquire_region(audio, bb[start:stop], start, expect=expect))
        elif not any(c.context_start == 0 and c.context_stop == count for c in candidates):
            recovered = self.acquire_region(audio, bb, 0, expect=expect)
            bounds = [stream.bounds for stream in recovered]
            streams = [
                stream
                for stream in streams
                if all(stream.bounds[1] <= lo or stream.bounds[0] >= hi for lo, hi in bounds)
            ] + recovered
        joined = []
        for stream in sorted(streams, key=lambda stream: stream.bounds):
            if joined and _continues(joined[-1], stream):
                previous = joined[-1]
                previous.rf_bounds = previous.bounds[0], max(previous.bounds[1], stream.bounds[1])
                previous.frame_result = m17.frame_result(previous.frames + stream.frames)
            else:
                joined.append(stream)
        return joined

    def acquire_region(self, audio, bb, start, *, expect, candidate=None):
        offset, full, core = self.discriminator(bb)
        rf_start, rf_stop = (start, start + len(bb)) if candidate is None else (candidate.start, candidate.stop)
        clock = audio.core_freq[rf_start : rf_stop - 1]
        if len(clock) < fsk4.MIN_CLOCK_S * audio.rate:
            return []
        skipped, clocks = self.clock_candidates(clock, audio.rate, expect=expect)
        rate, line = clocks[0]
        results = m17.inspect_streams(signal.resample_poly(full, 1, 4).astype(np.float32), audio.rate)
        streams = []
        advance = start / audio.rate + dsp.FRONT_END_ADVANCE / dsp.F4
        for result in results:
            frames = result["frames"]
            if len(results) > 1:
                lo = max(0, round(frames[0]["time_s"] * dsp.F4) - dsp.TRIM)
                hi = round((frames[-1]["time_s"] + m17.FRAME_S) * dsp.F4) + dsp.TRIM
                view = full[lo:hi]
                view_core = view[dsp.TRIM : -dsp.TRIM]
            else:
                view, view_core = full, core
            for frame in frames:
                frame["time_s"] = float(frame["time_s"] + advance)
            checked = any(f.get("crc_ok") for f in frames) or result.get("lich_lsf")
            if expect or skipped is None or checked:
                streams.append(Stream(candidate, result, offset, view, view_core, rate, line, skipped))
        if candidate is not None:
            if not streams:
                streams.append(Stream(candidate, m17.frame_result([]), offset, full, core, rate, line, skipped))
            elif len(results) == 1:
                stream = streams[0]
                lo, hi = stream.bounds
                stream.rf_bounds = min(lo, candidate.start / audio.rate), max(hi, candidate.stop / audio.rate)
        return streams

    def voice_results(self, plans, primary, origin, analysed_s, n, voice_dir, capped, *, decode=True):
        mapped = framed_voice.new_map(origin, analysed_s)
        timeline = framed_voice.ListenTimeline(analysed_s) if decode and n and voice_dir is not None else None
        values, notes = {}, []
        for index, (stream, plan) in enumerate(plans, 1):
            ident = f"over-{index:02d}"
            start, stop = stream.bounds
            start, stop = max(0.0, start), min(analysed_s, stop)
            if stop <= start:
                continue
            reason, decoded = "No M17 frame sync was found.", False
            if stream.frames and not decode:
                reason = plan.reason or "The signal could not be measured for voice decode."
            if stream.frames and decode:
                if n and voice_dir is not None:
                    _write_stream(framed_voice.over_frames_dir(voice_dir, n) / ident, n, plan, stream)
                readings, stream_notes = _voice(
                    plan,
                    n,
                    voice_dir if stream is primary else None,
                    capped,
                    keyup_t0_s=origin,
                    max_analysed_s=self.max_analysed_s,
                    analysed_s=analysed_s,
                    timeline=timeline,
                )
                reason, decoded = readings.get("voice_reason"), readings.get("voice_decoded", False)
                if stream is primary:
                    values, notes = readings, stream_notes
            over = _describe_stream(stream, plan)
            mapped["transmissions"].append(framed_voice.transmission(over, ident, start, stop, origin, reason, decoded))
        if timeline is not None:
            timeline.write(mapped, voice_dir, n)
        return mapped, values, notes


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
