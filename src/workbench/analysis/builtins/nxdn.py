"""Key-up-scope built-in: NXDN 4-level FSK, NXDN48 and NXDN96 (eye, levels, frames, call and voice frames). See
nxdn.md."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from workbench.analysis import digital_options, voice_hook
from workbench.analysis.builtins.fsk4 import (
    MIN_LINE,
    NO_EYE,
    RATE_TOLERANCE_HZ,
    SYNC_VALUE,
    Fsk4Analyser,
    Skipped,
    _clean,
)
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import source_sha256
from workbench.dsp import fsk4 as dsp
from workbench.dsp import nxdn
from workbench.dsp.fm import clock_line

NAME = "nxdn"
VERSION = "1.1.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

RATES = (48, 96)
NO_CLOCK = "no 2400 or 4800 Bd symbol clock"
NO_SYNC = "no NXDN frame sync"
SUMMARY = (
    "Measures an NXDN key-up (NXDN48 or NXDN96): eye and levels, RAN, frame counts, the call's unit and group IDs, "
    "cipher type, a BER estimate and AMBE+2 voice frames from NXDN48 and half-rate NXDN96, decoded when you set "
    "your own decoder."
)
OPTIONS = digital_options.OPTIONS
_TRUSTED = "the eye is open enough to trust the decisions"
_CALL = "a call message (VCALL or TX_REL) was read"
_VOICED = "an NXDN48 or half-rate NXDN96 key-up has voice frames"
VALUES = {
    "sync": SYNC_VALUE,
    "nxdn_rate": value(None, "48 (2400 symbols/s, 6.25 kHz channel) or 96 (4800 symbols/s, 12.5 kHz channel)."),
    "symbol_rate_hz": value("Hz", "Measured symbol clock: the strongest line near 2400 or 4800."),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "symbols": value("symbols", "Symbols the eye was fitted on."),
    "analysed_s": digital_options.ANALYSED_S,
    "outer_hz": value("Hz", "Outer symbol deviation through the NXDN receive filter (1050 or 2400 nominal)."),
    "inner_hz": value("Hz", "Inner symbol deviation through the NXDN receive filter (350 or 800 nominal)."),
    "ratio": value("ratio", "Inner over outer deviation (0.333 nominal)."),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the NXDN eye."),
    "eye_open": value("fraction", "NXDN eye opening: 1 is fully open, 0 or below is closed."),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view."),
    "decisions_reliable": value(None, "False when the eye SNR is under 6 dB: the fitted levels are not measurements."),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null."),
    "nominal_outer_hz": value("Hz", "The rate's nominal outer deviation: 1050 (NXDN48) or 2400 (NXDN96)."),
    "nominal_inner_hz": value("Hz", "The rate's nominal inner deviation: 350 or 800."),
    "outer_vs_nominal_pct": value("%", "Outer deviation against the nominal, in percent.", _TRUSTED),
    "inner_vs_nominal_pct": value("%", "Inner deviation against the nominal, in percent.", _TRUSTED),
    "nxdn_frames": value("frames", "Frames found: a frame sync word on the frame grid with a LICH that passes."),
    "nxdn_frames_expected": value("frames", "Frame slots from the first frame found to the last."),
    "nxdn_frame_share": value("fraction", "Frames found over frames expected."),
    "nxdn_ran": value(None, "The radio access number (0-63) most SACCHs carry, or null when none passed its CRC."),
    "nxdn_rans_seen": value(None, "How many different RANs were read: 1 on a healthy over."),
    "nxdn_rf_channel": value(None, "The LICH's RF channel type: RCCH, RTCH, RDCH (conventional) or RTCH-C."),
    "nxdn_direction": value(None, "inbound (from a mobile) or outbound, from the LICH."),
    "nxdn_sacch_ok": value("blocks", "SACCH blocks whose CRC passed."),
    "nxdn_facch1_ok": value("blocks", "FACCH1 blocks whose CRC passed."),
    "nxdn_messages": value(None, "FACCH1 messages read, by name: VCALL, TX_REL and so on."),
    "nxdn_call": value(None, "group, individual, broadcast or another call type.", _CALL),
    "nxdn_src": value(None, "The source unit ID (16 bits).", _CALL),
    "nxdn_dst": value(None, "The destination: a group ID or a unit ID (16 bits).", _CALL),
    "nxdn_call_from": value(None, "Where the call was read: facch1, or sacch (four SACCHs of a superframe).", _CALL),
    "nxdn_cipher": value(None, "none, scramble, des or aes, from the VCALL; null when only a TX_REL was read.", _CALL),
    "nxdn_key_id": value(None, "The cipher key ID from the VCALL, or null.", _CALL),
    "nxdn_voice_frames": value(
        "frames",
        "72-bit AMBE+2 frames in the key-up's frames file (four per voice frame), erasures included. The workbench "
        "does not decode them itself: with an NXDN voice decoder set in the config it hands the file to it (voice_*).",
        _VOICED,
    ),
    "ber_est": value(
        "fraction",
        "Lower-bound bit error rate over the bits the spec's codes protect: the frame sync word, the LICH and the "
        "SACCH and FACCH1 blocks whose CRC passed. Never the voice bits.",
    ),
    "ber_bits": value("bits", "Coded bits the BER estimate covers."),
    "ber_frames": value("frames", "Frames the BER estimate covers."),
    **voice_hook.values_declared("nxdn"),
}
UNITS = units(VALUES)
FRAMES_LAYOUT = (
    "10-byte records, one per 20 ms AMBE+2 frame: a status byte (0 received, 1 erasure: the frame was not found or "
    "that half of it carried signalling, and the payload is zero) then the frame's 72 bits, MSB first, as they are "
    "on air with NXDN's scrambling removed; no vocoder FEC or de-interleave is applied."
)
ERASURE = b"\x01" + bytes(9)
NXDN96_LAYOUT = (
    "10-byte records, one per 20 ms AMBE+2 frame: a status byte (0 received, 1 erasure: a voice frame was lost, "
    "and the payload is zero) then 72 bits, MSB first, as they are on air with NXDN's scrambling removed. "
    "Signalling frames take no audio time."
)
VIEW_NOTE = (
    "The headline view is the NXDN receive filter (root-raised cosine alpha 0.2 and an integrate over one symbol): "
    "an ideal transmitter reads +-{outer:.0f} Hz outer and +-{inner:.0f} Hz inner there."
)
ENCRYPTED_REASON = "The call is encrypted: its voice is not handed to the decoder."
ENCRYPTED_NOTE = (
    "The call is encrypted ({cipher}): the frames file holds cipher text and was not handed to the decoder."
)
NXDN96_NOTE = "Voice not handled: NXDN96 full-rate voice is unsupported."
NXDN96_UNKNOWN_NOTE = "Voice not extracted: the NXDN96 voice option could not be read."
HALF_RATE_VOICE = 2
VOICE_PAYLOAD_OFFSET_S = {48: 0.02, 96: 0.01}  # 48 symbols from RF frame sync to the voice payload


def voice_frames(found: dict, instants: np.ndarray, rate: int) -> dict | None:
    """Collect AMBE+2 records between the first and last voiced RF frames, filling lost voice with erasures."""
    carries_voice = all if rate == 96 else any
    voiced = [f for f in found["frames"] if carries_voice(v is not None for v in f["voice"])]
    if not voiced:
        return None
    by_index = {f["index"]: f for f in found["frames"]}
    out = bytearray()
    last_voice = voiced[0]["index"]
    for index in range(voiced[0]["index"], voiced[-1]["index"] + 1):
        frame = by_index.get(index)
        if rate == 96:
            if frame is not None:
                if not all(v is not None for v in frame["voice"]):
                    continue
                last_voice = index
            elif (index - last_voice) % 2:
                continue  # voice alternates with signalling, which takes no audio time
        for packed in frame["voice"] if frame else [None] * 4:
            out += ERASURE if packed is None else b"\x00" + packed
    return {
        "data": bytes(out),
        "frames": len(out) // 10,
        "erasures": sum(1 for i in range(0, len(out), 10) if out[i] == 1),
        "t0": float(instants[voiced[0]["start"]]) / dsp.F4,
    }


def write_frames(voice: dict, n: int, folder: Path, rate: int) -> None:
    """Write `{n}.frames` and `{n}.json` (format `nxdn-ambe72-v1`) from `voice_frames`' result."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.frames").write_bytes(voice["data"])
    description = {
        "format": "nxdn-ambe72-v1",
        "frame_ms": 20,
        "frames": voice["frames"],
        "erasures": voice["erasures"],
        "t0": round(voice["t0"], 4),
        "rate": rate,
        "layout": NXDN96_LAYOUT if rate == 96 else FRAMES_LAYOUT,
    }
    (folder / f"{n}.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")


class NxdnAnalyser(Fsk4Analyser):
    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS

    def clock_candidates(self, x: np.ndarray, sample_rate: int, *, expect: bool = False):
        lines = sorted(
            ((rate, clock_line(x, sample_rate, nxdn.SYMBOL_RATE[rate], RATE_TOLERANCE_HZ)) for rate in RATES),
            key=lambda item: -item[1],
        )
        found = [item for item in lines if item[1] >= MIN_LINE]
        return (None if found else Skipped(NO_CLOCK)), (lines if expect else found)

    @staticmethod
    def frame_counts(found, values):
        frames = found["frames"]
        lich = Counter((f["lich"]["rf"], f["lich"]["outbound"]) for f in frames).most_common(1)[0][0]
        values.update(
            nxdn_frames=len(frames),
            nxdn_frames_expected=found["slots"],
            nxdn_frame_share=_clean(len(frames) / found["slots"], 3),
            nxdn_ran=found["ran"],
            nxdn_rans_seen=found["rans_seen"],
            nxdn_rf_channel=lich[0],
            nxdn_direction="outbound" if lich[1] else "inbound",
            nxdn_sacch_ok=sum(1 for f in frames if f["sacch"] and f["sacch"]["ok"]),
            nxdn_facch1_ok=sum(1 for f in frames for m in f["facch1"] if m["ok"]),
            nxdn_messages=dict(sorted(found["messages"].items())),
        )

    def sync_eye(self, full, core, candidates):
        fallback = None
        for rate, line in candidates:
            sps = dsp.F4 // nxdn.SYMBOL_RATE[rate]
            rx = nxdn.rx_taps(sps)
            matched_view = self.fit_matched_eye(core, rx, sps=sps)
            if matched_view is None:
                continue
            levels, instants = dsp.slice_symbols(full, rx, matched_view[0]["slope"], sps)
            found = nxdn.inspect(nxdn.to_dibits(levels))
            setup = rate, line, sps, matched_view, instants, found
            if found is not None:
                return setup
            if fallback is None:
                fallback = setup
        return fallback

    def protocol_results(
        self, rate, found, instants, values, notes, say, n, frames_dir, voice_dir, decoder, capped, *, keyup_t0_s
    ):
        if found["rans_seen"] > 1:
            notes.append(f"{found['rans_seen']} different RANs were read in this key-up.")
        call = found["call"]
        if call:
            values.update(
                nxdn_call=call["call"],
                nxdn_src=call["src"],
                nxdn_dst=call["dst"],
                nxdn_call_from=call["from"],
                nxdn_cipher=call.get("cipher"),
                nxdn_key_id=call.get("key"),
            )
        errors, bits, counted = found["ber"]
        values.update(ber_est=_clean(errors / bits, 5) if bits else None, ber_bits=bits, ber_frames=counted)
        if values["nxdn_frame_share"] < 0.8:
            notes.append(f"BER covers {counted} of {found['slots']} frames; the true rate is higher.")
        elif bits < 2000:
            notes.append(f"BER covers only {bits} bits, so the rate is coarse.")
        say(0.7)
        if rate == 96 and (call or {}).get("mode") != HALF_RATE_VOICE:
            if any(v is not None for frame in found["frames"] for v in frame["voice"]):
                notes.append(NXDN96_NOTE if call else NXDN96_UNKNOWN_NOTE)
            return
        voice = voice_frames(found, instants, rate)
        if voice is not None:
            values["nxdn_voice_frames"] = voice["frames"]
            if frames_dir is not None and n:
                write_frames(voice, n, frames_dir, rate)
                # A call read as ciphered is held back; one whose cipher was not read (only a TX_REL) is handed over.
                if values.get("nxdn_cipher") not in (None, "none"):
                    notes.append(ENCRYPTED_NOTE.format(cipher=values["nxdn_cipher"]))
                    if decoder:
                        values.update(voice_decoded=False, voice_reason=ENCRYPTED_REASON)
                elif decoder:
                    voice_values, voice_notes = voice_hook.decode(
                        "nxdn",
                        decoder,
                        frames_dir / f"{n}.frames",
                        n,
                        voice_dir,
                        capped,
                        voice_t0_s=keyup_t0_s + voice["t0"] + VOICE_PAYLOAD_OFFSET_S[rate],
                        max_analysed_s=self.max_analysed_s,
                    )
                    values.update(voice_values)
                    notes.extend(voice_notes)

    def run(
        self,
        audio: KeyAudio,
        *,
        near_gap: bool = False,
        progress=None,
        expect: bool = False,
        n: int | None = None,
        voice_dir: Path | None = None,
        frames_dir: Path | None = None,
        decoder: dict | None = None,
    ) -> dict | Skipped:
        say = progress or (lambda frac: None)
        skipped, candidates, n_cap = self.select_clocks(audio, expect=expect)
        if skipped is not None:
            if not expect:
                return skipped
            if not candidates:
                return self.short_diagnostic(skipped, n_cap, audio, near_gap, say)
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        say(0.0)
        offset, full, core = self.discriminator(bb)
        setup = self.sync_eye(full, core, candidates)
        if setup is None:
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(None, candidates[0][1], offset, analysed_s)
            notes = self.diagnostic_notes(skipped, "An eye fit is needed to search for NXDN frame sync.")
            notes.extend([NO_EYE, *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say)
        rate, line, sps, matched_view, instants, found = setup
        if found is None and not expect:
            return Skipped(NO_SYNC)
        say(0.5)
        matched, _, symbols = matched_view
        nominal_outer, nominal_inner = nxdn.NOMINAL_HZ[rate]
        baud = nxdn.SYMBOL_RATE[rate]
        measured = dsp.sym_rate(audio.core_freq[:n_cap], audio.rate)[0]
        if abs(measured - baud) > RATE_TOLERANCE_HZ:  # the strongest line is not the clock: no finer figure
            measured = float(baud) if line >= MIN_LINE else None
        try:
            views = self.fit_synced_views(core, matched_view, "nxdn", sps=sps)
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            if not expect:
                return Skipped(NO_EYE)
            values = self.diagnostic_clock(measured, line, offset, analysed_s)
            values.update(
                nxdn_rate=rate,
                nxdn_frames=len(found["frames"]) if found else 0,
                eye_snr_db=_clean(matched["eye_snr_db"], 1),
            )
            sync_note = "NXDN frame sync was found." if found else "No NXDN frame sync was found."
            notes = self.diagnostic_notes(skipped, sync_note)
            notes.extend(["The raw eye could not be fitted.", *self.capture_notes(capped, near_gap)])
            return self.diagnostic(values, notes, say, sync=found is not None)
        values = {"nxdn_rate": rate, **self.clock_values(measured, line, offset, matched, analysed_s)}
        values.update(self.eye_values(matched, views["raw"][0]))
        notes = [VIEW_NOTE.format(outer=nominal_outer, inner=nominal_inner), *self.capture_notes(capped, near_gap)]
        self.add_reliability(values, notes, matched)
        self.add_nominal(values, (nominal_outer, nominal_inner))
        if found is not None:
            self.frame_counts(found, values)
        self.compare_nominal(values, matched)
        if found is not None:
            if skipped is not None:
                notes.extend(self.diagnostic_notes(skipped, "NXDN frame sync was found."))
            self.protocol_results(
                rate,
                found,
                instants,
                values,
                notes,
                say,
                n,
                frames_dir,
                voice_dir,
                decoder,
                capped,
                keyup_t0_s=audio.t0 + audio.a0 / audio.rate,
            )
        else:
            values.update(sync=False, nxdn_frames=0)
            notes.extend(self.diagnostic_notes(skipped, "No NXDN frame sync was found."))
        return self.finish_synced(views, symbols, values, notes, say, sps=sps)


def gate(audio: KeyAudio) -> tuple[Skipped | None, list[tuple[int, float]], int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, the rates whose
    clock line stands 10 times above the median as `(rate, line)`, strongest first, the samples inside the cap)."""
    return NxdnAnalyser(digital_options.DEFAULT_MAX_ANALYSED_S).select_clocks(audio)


def run(
    audio: KeyAudio,
    *,
    max_analysed_s: float = digital_options.DEFAULT_MAX_ANALYSED_S,
    near_gap: bool = False,
    progress=None,
    expect: bool = False,
    n: int | None = None,
    voice_dir: Path | None = None,
    frames_dir: Path | None = None,
    decoder: dict | None = None,
) -> dict | Skipped:
    """Gate the key-up (a 2400 or 4800 Bd clock, then NXDN frame sync words on a frame grid), then measure it.
    Returns `Skipped` or the result. With `expect`, a valid clock can produce an eye without frame sync.

    `frames_dir` is where the AMBE+2 frames file goes (`{n}.frames` and `{n}.json`); None writes nothing. `decoder` is
    the config's `decoders.nxdn`: when it is set and a frames file was written, the owner's program decodes the voice
    from it into `voice_dir` (`k{n:02d}-voice.wav`)."""
    return NxdnAnalyser(max_analysed_s).run(
        audio,
        near_gap=near_gap,
        progress=progress,
        expect=expect,
        n=n,
        voice_dir=voice_dir,
        frames_dir=frames_dir,
        decoder=decoder,
    )
