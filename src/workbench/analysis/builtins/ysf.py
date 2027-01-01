"""Receive-only Yaesu System Fusion signalling and C4FM measurements."""

from collections import Counter

from scipy import signal

from workbench.analysis import digital_options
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
        # No voice decoder. Select the first confirmed over regardless of payload.
        return False

    def run(self, audio, *, near_gap=False, expect=False, progress=None):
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
            result = self.finish_synced(views, symbols, values, notes, say)
        if over.found:
            result["ysf_overs"] = []
            for item in acquired:
                if item.found:
                    times = audio.t0 + audio.a0 / audio.rate + item.keyup_instants() / fsk4.F4
                    result["ysf_overs"].append(
                        [{**frame, "t0_s": round(float(times[frame["start"]]), 6)} for frame in item.found["frames"]]
                    )
            if len(result["ysf_overs"]) > 1:
                result["notes"].append(
                    "Measurements describe the first YSF over. The frame log includes every confirmed over."
                )
        return result


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    expect: bool = False,
    progress=None,
) -> dict | Skipped:
    return YsfAnalyser(max_analysed_s).run(audio, near_gap=near_gap, expect=expect, progress=progress)
