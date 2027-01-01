"""Receive-only Yaesu System Fusion signalling and C4FM measurements."""

import json
from collections import Counter
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from scipy import signal

from workbench import decoders
from workbench.analysis import digital_options, framed_voice, voice_hook
from workbench.analysis.builtins.fsk4 import MIN_LINE, NO_EYE, RATE_TOLERANCE_HZ, SYNC_VALUE, Skipped
from workbench.analysis.declare import units, value
from workbench.analysis.framed_fsk import FramedFskAnalyser, FrameSync
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.dsp import fsk4, p25, ysf

NAME = "ysf"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures Yaesu System Fusion (YSF) C4FM and reads the mode, DG-ID, callsigns and signalling errors."
OPTIONS = digital_options.OPTIONS
NO_SYNC = "No YSF frame sync with a valid frame information channel (FICH) was found."
_CSD = "a callsign data block passed its CRC and the field contained printable text"
VALUES = {
    "sync": SYNC_VALUE,
    "symbol_rate_hz": value("Hz", "Measured symbol clock near 4800 Bd."),
    "symbol_line": value(
        "x median", "Clock line over the spectrum median, or over the local median on filtered recovery."
    ),
    "carrier_offset_hz": value("Hz", "Carrier offset from the spectral centroid."),
    "symbols": value("symbols", "Symbols used to fit the eye."),
    "analysed_s": digital_options.ANALYSED_S,
    "outer_hz": value("Hz", "Outer deviation through the root-raised cosine receive filter."),
    "inner_hz": value("Hz", "Inner deviation through the root-raised cosine receive filter."),
    "ratio": value("ratio", "Inner divided by outer deviation."),
    "eye_snr_db": value("dB", "Closest level spacing over twice the RMS error."),
    "eye_open": value("fraction", "Matched eye opening. Zero or below means closed."),
    "eye_open_raw": value("fraction", "Raw discriminator eye opening."),
    "decisions_reliable": value(None, "False when the eye SNR is below 6 dB."),
    "decisions_reason": value(None, "Why the fitted levels are unreliable.", "the eye is closed"),
    "nominal_outer_hz": value("Hz", "Outer deviation for the signalled width, 2700 wide or 1350 narrow."),
    "nominal_inner_hz": value("Hz", "Inner deviation for the signalled width, 900 wide or 450 narrow."),
    "outer_vs_nominal_pct": value("%", "Outer deviation relative to nominal.", "the eye is reliable"),
    "inner_vs_nominal_pct": value("%", "Inner deviation relative to nominal.", "the eye is reliable"),
    "ysf_mode": value(None, "Data type of the first communication frame, or first valid FICH."),
    "ysf_call": value(None, "Call mode from the FICH."),
    "ysf_dg_id": value(None, "Seven-bit digital group ID from the FICH."),
    "ysf_narrow": value(None, "True when the FICH declares narrow deviation."),
    "ysf_src": value(None, "Source callsign.", _CSD),
    "ysf_dst": value(None, "Destination callsign, group or radio ID.", _CSD),
    "ysf_downlink": value(None, "Downlink callsign.", _CSD),
    "ysf_uplink": value(None, "Uplink callsign.", _CSD),
    **voice_hook.values_declared("ysf"),
    "ysf_voice_frames": value("frames", "20 ms voice records including erasures.", "voice was found"),
    "ysf_decoder_mode": value(
        None, "Decoder setting for this over, dmr for V/D or p25 for Voice FR.", "voice was found"
    ),
    "ysf_frames": value("frames", "Sync words with a valid FICH, even if the payload ends early."),
    "ysf_frames_expected": value("frames", "100 ms slots between the first and last valid FICH, inclusive."),
    "ysf_frame_share": value("fraction", "Valid frame headers over slots spanned."),
    "ysf_headers": value("frames", "Header frames read."),
    "ysf_communications": value("frames", "Communication frames read."),
    "ysf_terminators": value("frames", "Terminator frames read."),
    "ysf_csd_ok": value("blocks", "Callsign blocks that passed CRC."),
    "ysf_csd_failed": value("blocks", "Callsign blocks rejected by CRC."),
    "ber_errors": value("bits", "Differences from sync and the re-encoded, checked FICH."),
    "ber_bits": value("bits", "Bits checked, 240 for each valid frame header."),
    "ber_frames": value("frames", "Frames covered by the signalling error estimate."),
    "ber_est": value("fraction", "Signalling error estimate on checked frames, excluding payload and missing frames."),
}


def _measure(frames, values, notes):
    first = next((f for f in frames if f["fi"] == 1), frames[0])
    count = len(frames)
    expected = max(count, 1 + round((frames[-1]["start"] - frames[0]["start"]) / ysf.FRAME))
    errors = sum(f["sync_errors"] + f["fich_errors"] for f in frames)
    kinds = Counter(f["fi"] for f in frames)
    values.update(
        sync=True,
        ysf_frames=count,
        ysf_frames_expected=expected,
        ysf_frame_share=round(count / expected, 5),
        ysf_headers=kinds[0],
        ysf_communications=kinds[1],
        ysf_terminators=kinds[2],
        ysf_csd_ok=sum(f["csd_ok"] for f in frames),
        ysf_csd_failed=sum(f["csd_failed"] for f in frames),
        ysf_mode=ysf.MODES[first["dt"]],
        ysf_call=ysf.CALLS[first["cm"]],
        ysf_dg_id=first["dg_id"],
        ysf_narrow=first["narrow"],
        ber_errors=errors,
        ber_bits=count * 240,
        ber_frames=count,
        ber_est=round(errors / (count * 240), 7),
    )
    for field in ("src", "dst", "downlink", "uplink"):
        seen = {f[field] for f in frames if field in f}
        if len(seen) == 1:
            values[f"ysf_{field}"] = seen.pop()
        elif seen:
            notes.append(f"Conflicting {field} values were read. See the individual frames.")
    if first["cm"] == 1 and values.get("ysf_dst") == "**********":
        values["ysf_call"] = "Group/CQ"
    if expected > count:
        notes.append(
            f"{expected - count} frame slots inside the over have no checked FICH. The error rate excludes them."
        )
    if not frames[-1]["complete"]:
        notes.append("The last frame ended before its payload was complete.")


def _codec(frame):
    if frame["fi"] == 1 and frame["complete"] and frame["dt"] != 1:
        return "p25" if frame["dt"] == 3 else "dmr"
    return None


def _voice_segments(over, rate):
    """A codec change needs a fresh decoder even when the carrier never drops."""
    if not over.found:
        yield over
        return
    frames = over.found["frames"]
    cuts = [0]
    current = None
    for i, frame in enumerate(frames):
        mode = _codec(frame)
        if mode:
            if current and mode != current:
                cuts.append(i)
            current = mode
    if len(cuts) == 1:
        yield over
        return
    # Preserve the original sampling context and RF measurements. Only the
    # voice map and per-transmission files split at the new codec's sync.
    times = over.keyup_instants() / fsk4.F4
    for lo, hi in pairwise([*cuts, len(frames)]):
        candidate = over.candidate
        if candidate is not None:
            start = round(times[frames[lo]["start"]] * rate) if lo else candidate.start
            stop = round(times[frames[hi]["start"]] * rate) if hi < len(frames) else candidate.stop
            candidate = replace(candidate, start=start, stop=stop)
        sync = replace(over.sync, found={"frames": frames[lo:hi]})
        yield replace(over, candidate=candidate, sync=sync)


def _describe(over):
    if not over.found:
        return framed_voice.VoiceOver(over, reason=NO_SYNC)
    frames = over.found["frames"]
    times = over.keyup_instants() / fsk4.F4
    first = float(times[frames[0]["start"]])
    end = float(times[frames[-1]["start"]]) + 0.1
    signals = []
    parts = []
    mode = None
    for frame in frames:
        at = float(times[frame["start"]])
        codec = _codec(frame)
        if codec is None:
            if frame["complete"]:
                signals.append((at, at + 0.1))
            continue
        mode = mode or codec
        blocks = ysf.voice_blocks(frame)
        if blocks[0] is None:
            signals.append((at, at + 0.06))
        for i, block in enumerate(blocks):
            if block is not None:
                parts.append((at + i * framed_voice.FRAME_S, block))
    description = framed_voice.VoiceOver(over, signalling=signals, rf_bounds=(first, end))
    if not parts:
        description.reason = "No complete YSF voice frames were found."
        return description
    start = parts[0][0]
    records = []
    data = bytearray()
    for at, block in parts:
        position = round((at - start) / framed_voice.FRAME_S)
        while len(records) < position:
            offset = len(records) * framed_voice.FRAME_S
            centre = start + offset + 0.01
            kind = "non_voice" if any(lo <= centre < hi for lo, hi in signals) else "lost"
            records.append((offset, kind))
            data.extend(b"\x01" + bytes(len(block)))
        records.append((at - start, "received"))
        data.extend(b"\x00" + block)
    description.voice = {
        "decoder_mode": mode,
        "data": bytes(data),
        "t0": start,
        "records": records,
        "frames": len(records),
        "erasures": len(records) - len(parts),
    }
    return description


def _write_frames(voice, n, folder, acquisition):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": decoders.MODES[voice["decoder_mode"]]["format"],
        "source": "ysf",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 7),
        "record_t0_s": [round(voice["t0"] + offset, 7) for offset, _ in voice["records"]],
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


class YsfAnalyser(FramedFskAnalyser):
    name, version, sha256, scope = NAME, VERSION, SHA256, SCOPE
    units = units(VALUES)

    def clock_candidates(self, x, sample_rate, *, expect=False):
        skipped, readings = super().clock_candidates(x, sample_rate, expect=expect)
        if skipped is None:
            return None, readings
        # Noise above the channel can hide the clock in the raw derivative.
        # Judge the filtered line against its neighbourhood, not the stopband.
        baud = fsk4.BAUD
        filtered = signal.fftconvolve(x, fsk4.rrc_taps(0.2, sample_rate // baud), mode="same")
        rate, line = fsk4.clock_reading(filtered, sample_rate, baud, RATE_TOLERANCE_HZ, band=(0.9 * baud, 1.1 * baud))
        if line >= MIN_LINE:
            return None, [(rate, line)]
        return skipped, readings

    def sync_eye(self, full, core, clocks, *, fit):
        taps = fsk4.rrc_taps(0.2)
        matched = self.fit_matched_eye(core, taps)
        if matched is None:
            return None
        levels, instants = fsk4.slice_symbols(full, taps, matched[0]["slope"], fit=fit)
        frames = ysf.inspect(p25.to_dibits(levels))
        return FrameSync(matched, instants, {"frames": frames} if frames else None, len(levels))

    @staticmethod
    def has_voice(over):
        return any(_codec(f) for f in over.found["frames"])

    @staticmethod
    def verified_sync(over):
        return any(_codec(f) and not f["sync_errors"] and not f["fich_errors"] for f in over.found["frames"])

    def run(
        self,
        audio,
        *,
        near_gap=False,
        expect=False,
        progress=None,
        n=None,
        frames_dir=None,
        voice_dir=None,
        voice_decoders=None,
    ):
        say = progress or (lambda frac: None)
        say(0.0)
        acquired, analysed_s, capped = self.acquire(audio, expect=expect)
        over = self.primary(acquired)
        if over.core is None:
            if not expect:
                return over.clock_skip
            return self.short_diagnostic(over.clock_skip, round(analysed_s * audio.rate), audio, near_gap, say)
        if not over.found and not expect:
            return Skipped(NO_SYNC if over.sync else NO_EYE)
        say(0.6)
        notes = self.capture_notes(capped, near_gap, clock_rate=over.rate)
        values = self.diagnostic_clock(over.rate, over.line, over.offset, analysed_s)
        if not over.sync:
            return self.diagnostic(values, [NO_EYE, *notes], say)
        matched, _, symbols = over.sync.matched_view
        values = self.clock_values(over.rate, over.line, over.offset, matched, analysed_s)
        if over.found:
            _measure(over.found["frames"], values, notes)
            self.add_nominal(values, (1350, 450) if values["ysf_narrow"] else (2700, 900))
        else:
            values.update(sync=False, ysf_frames=0)
            notes.extend(self.diagnostic_notes(over.clock_skip, NO_SYNC))
        try:
            views = self.fit_synced_views(over.core, over.sync.matched_view, "ysf")
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            result = self.diagnostic(values, [NO_EYE, *notes], say, sync=bool(over.found))
        else:
            values.update(self.eye_values(matched, views["raw"][0]))
            self.add_reliability(values, notes, matched)
            if over.found:
                self.compare_nominal(values, matched)
            result = self.finish_synced(views, symbols, values, notes, lambda f: say(min(0.8, f)))
        if over.found:
            segments = [part for item in acquired for part in _voice_segments(item, audio.rate)]
            voice_map, extra, voice_notes = framed_voice.analyse_voice(
                NAME,
                audio,
                analysed_s,
                segments,
                self.primary(segments),
                describe=_describe,
                write_frames=_write_frames,
                n=n,
                frames_dir=frames_dir,
                voice_dir=voice_dir,
                decoder=voice_decoders,
                capped=capped,
                max_analysed_s=self.max_analysed_s,
                count_key="ysf_voice_frames",
            )
            for key in voice_hook.CODEC2_VALUES:
                extra.pop(key, None)
            modes = [mode for f in over.found["frames"] if (mode := _codec(f))]
            if modes:
                extra["ysf_decoder_mode"] = modes[0]
                if len(set(modes)) > 1:
                    voice_notes.append(
                        "Voice format changed during the over. The card plays the first part. Use the Inspector timeline to hear all decoded parts."
                    )
            result["values"].update(extra)
            result["units"].update({key: unit for key, unit in self.units.items() if key in extra})
            result["notes"].extend(voice_notes)
            result["voice_map"] = voice_map
            result["series"].extend(voice_hook.playback_spectrogram(voice_dir, extra, voice_map))
            result["ysf_overs"] = []
            for item in acquired:
                if item.found:
                    times = audio.t0 + audio.a0 / audio.rate + item.keyup_instants() / fsk4.F4
                    result["ysf_overs"].append(
                        [{**frame, "t0_s": round(float(times[frame["start"]]), 6)} for frame in item.found["frames"]]
                    )
            if len(result["ysf_overs"]) > 1:
                result["notes"].append(
                    "Measurements describe the first over with voice, or the first confirmed over if none has voice. The frame log includes all confirmed overs."
                )
        say(1.0)
        return result


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    expect: bool = False,
    progress=None,
    n: int | None = None,
    frames_dir: Path | None = None,
    voice_dir: Path | None = None,
    voice_decoders: dict | None = None,
) -> dict | Skipped:
    return YsfAnalyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        expect=expect,
        progress=progress,
        n=n,
        frames_dir=frames_dir,
        voice_dir=voice_dir,
        voice_decoders=voice_decoders,
    )
