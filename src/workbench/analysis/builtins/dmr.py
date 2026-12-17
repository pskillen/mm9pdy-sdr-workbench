"""Dedicated DMR key-up analyser. See dmr.md."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from workbench.analysis import digital_options, framed_voice, voice_hook
from workbench.analysis.builtins import fsk4
from workbench.analysis.builtins.fsk4 import SYNC_VALUE, Fsk4Analyser, Skipped, _clean
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.analysis.transmissions import TransmissionCandidate
from workbench.dsp import dmr
from workbench.dsp import fsk4 as dsp

NAME = "dmr"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Measures a DMR key-up: burst eyes, levels, signalling, BER and AMBE+2 voice frames."
OPTIONS = digital_options.OPTIONS
NOMINAL = (1944.0, 648.0)
NO_SYNC = "no DMR burst sync"
_DMR = "a DMR sync was found"
VALUES = {
    "sync": SYNC_VALUE,
    **fsk4.SHARED_VALUES,
    "analysed_s": digital_options.ANALYSED_S,
    **fsk4.NOMINAL_VALUES,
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
    **voice_hook.values_declared(NAME),
    "voice_frames_skipped": value("frames", "Authentication and signature frames omitted from the audio. Zero on DMR."),
    "c2_energy_median": value("index", "Codec 2 energy index. Null on DMR."),
    "c2_lsp1_min_share": value("fraction", "Share of minimum Codec 2 LSP values. Null on DMR."),
}
UNITS = units(VALUES)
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


def voice_frames(found: dict, *, advance: int = 0) -> dict | None:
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
    records = []
    anchor = superframes[min(superframes)]["A"]["start"]
    previous = None
    for sf in sorted(superframes):
        got = superframes[sf]
        start = got["A"]["start"]
        if previous is not None:  # whole superframes whose A was not found
            missing = max(round((start - previous) / dsp.F4 / superframe_s) - 1, 0)
            out += ERASURE * 18 * missing
            first_lost = (previous - anchor) / dsp.F4 + superframe_s
            records.extend((first_lost + i * framed_voice.FRAME_S, "lost") for i in range(18 * missing))
        previous = start
        for index, letter in enumerate("ABCDEF"):
            burst = got.get(letter)
            at = (start - anchor) / dsp.F4 + index * 3 * framed_voice.FRAME_S
            records.extend((at + i * framed_voice.FRAME_S, "received" if burst else "lost") for i in range(3))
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
        "t0": (anchor + advance) / dsp.F4,
        "records": records,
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
        "record_t0_s": [voice["t0"] + offset for offset, _ in voice["records"]],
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


@dataclass
class DmrOver:
    found: dict | None
    candidate: TransmissionCandidate | None = None
    rf_bounds: tuple[float, float] | None = None


def _describe_voice(over: DmrOver) -> framed_voice.VoiceOver:
    found = over.found
    if found is None:
        return framed_voice.VoiceOver(over, reason="No DMR burst sync was confirmed.")
    advance = dsp.FRONT_END_ADVANCE
    voice = voice_frames(found, advance=advance)
    bursts = found["bursts"]
    starts = [(burst["start"] + advance) / dsp.F4 for burst in bursts]
    burst_s = dmr.BURST_SYMBOLS / dsp.BAUD
    signals = [(at, at + burst_s) for at, burst in zip(starts, bursts, strict=True) if burst["kind"] == "data"]
    reason = note = None
    if voice is None and any(burst["kind"] == "voice" for burst in bursts):
        reason = "DMR voice on a continuous carrier cannot be separated by slot."
        note = CONTINUOUS_NOTE
    elif voice is None:
        reason = "No DMR voice bursts were found."
    return framed_voice.VoiceOver(
        over, voice, reason, note, signalling=signals, rf_bounds=over.rf_bounds or (starts[0], starts[-1] + burst_s)
    )


def _write_over_frames(voice, n, folder, acquisition):
    write_frames(voice, n, folder)


class DmrAnalyser(Fsk4Analyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS
    alpha = 0.2

    def run(
        self,
        audio: KeyAudio,
        *,
        near_gap: bool = False,
        expect: bool = False,
        progress=None,
        n: int | None = None,
        voice_dir: Path | None = None,
        frames_dir: Path | None = None,
        decoder: dict | None = None,
    ) -> dict | Skipped:
        say = progress or (lambda frac: None)
        skipped, rate, line, n_cap = self.gate(audio, expect=expect)
        if skipped is not None and not skipped.reason.startswith(CLOCK_REASONS):
            return self.short_diagnostic(skipped, n_cap, audio, near_gap, say) if expect else skipped
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        mask, on_air, bursty = dsp.burst_mask(bb)
        say(0.0)
        offset, full, core = self.discriminator(bb)
        searched = len(full) >= 48 * dsp.SPS
        candidates = audio.transmission_candidates(n_cap)
        scale = dsp.F4 // audio.rate
        regions = [
            (
                candidate.context_start * scale - dsp.FRONT_END_ADVANCE,
                candidate.context_stop * scale - dsp.FRONT_END_ADVANCE,
            )
            for candidate in candidates
        ]
        inspected = dmr.inspect_overs(full, regions) if searched else []
        acquired = [DmrOver(bursts) for bursts in inspected if sum(1 for b in bursts["bursts"] if b["sync"]) >= 2]
        confirmed = len(acquired)
        for over in acquired:
            over.rf_bounds = _describe_voice(over).rf_bounds
        for candidate in candidates:
            lo, hi = candidate.start / audio.rate, candidate.stop / audio.rate
            matched = [over for over in acquired if lo < over.rf_bounds[1] and over.rf_bounds[0] < hi]
            if len(matched) == 1:
                over = matched[0]
                over.rf_bounds = min(lo, over.rf_bounds[0]), max(hi, over.rf_bounds[1])
        primary = next(
            (over for over in acquired if any(b["kind"] == "voice" for b in over.found["bursts"])),
            acquired[0] if acquired else None,
        )
        found = primary.found if primary else None
        acquired.extend(DmrOver(None, candidate) for candidate in candidates)
        if skipped is not None and found is not None and bursty:
            line = dsp.sym_rate(np.where(mask[:n_cap], audio.core_freq[:n_cap], 0.0), audio.rate)[1]
        if found is None and not expect:
            return skipped or Skipped(NO_SYNC)
        if found is not None and found["rate_hz"]:
            rate = found["rate_hz"]  # the SYNC train gives a finer clock reading
        keep = None
        if bursty and found is None:
            up = np.repeat(dsp.erode(mask, round(BURST_RAMP_S * dsp.IN_RATE)), dsp.F4 // dsp.IN_RATE)
            keep = np.zeros(len(full), bool)
            keep[: len(up)] = up[: len(full)]
            keep = keep[dsp.TRIM : -dsp.TRIM]
        instants = found["instants"] if found is not None else None
        eye = self.measure_eye(
            full,
            core,
            offset,
            rate,
            line,
            analysed_s,
            capped,
            near_gap,
            say,
            instants=instants,
            keep=keep,
            expect=expect and found is None,
        )
        evidence = {"dmr_sync_found": found is not None}
        if searched:
            evidence["dmr_bursts"] = len(found["bursts"]) if found else sum(len(o["bursts"]) for o in inspected)
        sync_note = (
            "DMR burst sync was found."
            if found is not None
            else "There were too few sync bursts to confirm DMR burst sync."
            if searched
            else "The signal was too short to search for DMR burst sync."
        )
        if isinstance(eye, Skipped):
            if not expect:
                return eye
            values = self.diagnostic_clock(rate, line, offset, analysed_s) | evidence | {"protocol": NAME}
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend([eye.reason, *self.capture_notes(capped, near_gap)])
            result = self.diagnostic(values, notes, say, sync=found is not None)
            voice_map = framed_voice.voice_coverage(audio, analysed_s, acquired, _describe_voice)
            if voice_map["transmissions"]:
                result["voice_map"] = voice_map
            return result
        values, notes = eye.values, eye.notes
        values.update(evidence)
        if found is not None:
            notes.append(DMR_VIEW_NOTE)
            voice_map = self.protocol_results(
                audio,
                acquired,
                primary,
                analysed_s,
                on_air,
                values,
                notes,
                capped,
                n,
                frames_dir,
                voice_dir,
                decoder,
                confirmed=confirmed,
            )
        else:
            voice_map = framed_voice.voice_coverage(audio, analysed_s, acquired, _describe_voice)
            values["sync"] = False
            notes.extend(self.diagnostic_notes(skipped, sync_note))
            if keep is not None and eye.table is not None:
                notes.append(NO_SYNC_BURSTS_NOTE)
        say(0.7)
        say(0.8)
        if values.get("ber_est") is not None:
            if values["dmr_burst_share"] is None or values["dmr_burst_share"] < 0.8:
                notes.append(
                    f"BER covers {values['ber_frames']} of about {values['dmr_bursts_expected']} bursts; the true "
                    "rate is higher."
                )
            elif values["ber_bits"] < 2000:
                notes.append(f"BER covers only {values['ber_bits']} bits, so the rate is coarse.")
        values["protocol"] = NAME
        self.add_nominal(values, NOMINAL)
        self.compare_nominal(values, values)
        eye.series.extend(voice_hook.playback_spectrogram(voice_dir, values, voice_map))
        result = self.finish_eye(eye, full, core, say, response_skip=HF_BURST_NOTE if bursty else None)
        if voice_map["transmissions"]:
            result["voice_map"] = voice_map
        return result

    def protocol_results(
        self,
        audio,
        acquired,
        primary,
        analysed_s,
        on_air,
        values,
        notes,
        capped,
        n,
        frames_dir,
        voice_dir,
        decoder,
        *,
        confirmed,
    ):
        over = _describe_voice(primary)
        measurement_s = analysed_s
        if confirmed > 1:
            lo, hi = over.rf_bounds
            measurement_s = hi - lo
            lo, hi = round(lo * audio.rate), round(hi * audio.rate)
            _, on_air, _ = dsp.burst_mask(audio.bb[audio.a0 + lo : audio.a0 + hi])
        readings, decode_notes = _dmr_values(primary.found, measurement_s, on_air, over.voice)
        values.update(readings)
        notes.extend(decode_notes)
        errors, bits, counted = primary.found["ber"]
        values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
        voice_map, voice_values, voice_notes = framed_voice.analyse_voice(
            NAME,
            audio,
            analysed_s,
            acquired,
            primary,
            describe=_describe_voice,
            write_frames=_write_over_frames,
            n=n,
            frames_dir=frames_dir,
            voice_dir=voice_dir,
            decoder=decoder,
            capped=capped,
            max_analysed_s=self.max_analysed_s,
            count_key="dmr_voice_frames",
        )
        values.update(voice_values)
        notes.extend(voice_notes)
        return voice_map


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    expect: bool = False,
    progress=None,
    n: int | None = None,
    voice_dir: Path | None = None,
    frames_dir: Path | None = None,
    decoder: dict | None = None,
) -> dict | Skipped:
    """Measure a DMR key-up and optionally write its frames and decoded voice."""
    return DmrAnalyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        expect=expect,
        progress=progress,
        n=n,
        voice_dir=voice_dir,
        frames_dir=frames_dir,
        decoder=decoder,
    )
