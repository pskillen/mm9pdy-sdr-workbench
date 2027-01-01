"""The decoded voice of a digital key-up whose frames the owner's own decoder reads (`decoders.<mode>` in the
workbench config): run it on the key-up's frames file and read what it wrote like M17 voice. One call for every mode
that hands over a frames file of its own (`dmr`, `p25`, `nxdn` and `dpmr`).

    decode(mode, setting, frames_file, n, voice_dir, capped, max_analysed_s=...) -> (values, notes)

`mode` is a key of `decoders.MODES`; `setting` is the validated `decoders.<mode>` setting; `frames_file` is the
key-up's frames file; `n` is its key-up number and `voice_dir` the folder (the mode's revision folder) the voice
files `k{n:02d}-voice.wav` and `.mp3` are written to, or None to write none; `capped` says the key-up was longer than
the analysed length, given by `max_analysed_s`. The values are `values_declared(mode)`'s keys. Every failure is `voice_decoded` false with a plain
reason and a note, and never costs the key-up its other results.
"""

from __future__ import annotations

import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from workbench import decoders
from workbench.analysis.builtins import fsk4
from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.declare import value
from workbench.analysis.digital_options import DEFAULT_MAX_ANALYSED_S
from workbench.dsp import voice as voice_levels
from workbench.store import mp3
from workbench.store.wav import write_wav

# voice_codec on each mode: the voice's bit rate, never 3200 (that one gives the Codec 2-only readings).
RATES = {"dmr": 2450, "p25": 7200, "nxdn": 2450, "dpmr": 2450}
CODECS = {"dmr": "AMBE+2", "p25": "IMBE", "nxdn": "AMBE+2", "dpmr": "AMBE+2"}
# Historical DMR results also carry these fields.
CODEC2_VALUES = ("voice_frames_skipped", "c2_energy_median", "c2_lsp1_min_share")

DECODER = "a voice decoder is set for the mode and the key-up has voice frames"
VOICE = "the voice was decoded"
VOICE_ORIGIN = value("s", "Capture time at sample zero of the decoded voice, when known.", VOICE)


def values_declared(mode: str) -> dict:
    """The `voice_*` values an analyser declares when it hands its frames to `decoders.<mode>`."""
    setting = "decoders.dmr or decoders.p25" if mode == "ysf" else f"decoders.{mode}"
    codec = "AMBE+2 or IMBE" if mode == "ysf" else CODECS[mode]
    return {
        "voice_decoded": value(
            None,
            f"True when the voice was decoded to audio by the owner's own decoder ({setting}) and written.",
            DECODER,
        ),
        "voice_reason": value(None, "The plain reason the voice was not decoded, or null when it was.", DECODER),
        "voice_decoder": value(
            None, "The program name (the last part of argv[0]) of the decoder that was run, success or not.", DECODER
        ),
        "voice_decoder_sha256": value(
            None, "SHA-256 of that program's file. Null when the file could not be read.", DECODER
        ),
        "voice_codec": value("bit/s", f"The voice's codec rate ({codec}).", VOICE),
        "voice_t0_s": VOICE_ORIGIN,
        "voice_s": value("s", "Length of the decoded audio, the silence for erasure frames included.", VOICE),
        "voice_frames": value("frames", "Frames received (not erasures) the voice was decoded from.", VOICE),
        "voice_frames_missing": value("frames", "Erasure frames: silence in the audio.", VOICE),
        "voice_active_share": value("fraction", "Share of the decoded audio's 20 ms blocks above -55 dBFS.", VOICE),
        "voice_rms_dbfs": value("dBFS", "RMS of the decoded speech over the blocks that are not silence.", VOICE),
        "voice_peak_dbfs": value("dBFS", "Peak of the decoded audio.", VOICE),
        "voice_low_share": value("fraction", "Share of the decoded speech's energy under 300 Hz.", VOICE),
        "voice_silent": value(None, "True when voice_active_share is under 0.05: a muted microphone.", VOICE),
        "voice_quiet": value(None, "True when voice_rms_dbfs is under -36 dBFS. A warning, not a verdict.", VOICE),
        "voice_bass_heavy": value(None, "True when voice_low_share is over 0.7. A warning, not a verdict.", VOICE),
        "voice_file": value(None, "The decoded voice's WAV (8 kHz mono) in the revision folder.", VOICE),
        "voice_mp3_file": value(None, "The decoded voice's MP3, or null when an MP3 could not be made.", VOICE),
    }


def one_line(error: Exception) -> str:
    return " ".join(str(error).split())[:160] or type(error).__name__


def frame_notes(
    frames: int, missing: int, skipped: int, capped: bool, *, max_analysed_s: float = DEFAULT_MAX_ANALYSED_S
) -> list[str]:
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
        notes.append(f"The decoded voice covers the first {max_analysed_s:g} s of the key-up.")
    return notes


def measure_voice(
    pcm: np.ndarray,
    slots: list[bytes | None],
    rate: int,
    counts: tuple[int, int, int],
    n: int | None,
    voice_dir: Path | None,
    capped: bool,
    *,
    voice_t0_s: float | None = None,
    playback_pcm: np.ndarray | None = None,
    playback_series: list[dict] | None = None,
    max_analysed_s: float = DEFAULT_MAX_ANALYSED_S,
) -> tuple[dict, list[str]]:
    """The values and notes of decoded audio, whoever decoded it: the readings, the flags, the 8 kHz WAV
    (`voice_dir/k{n:02d}-voice.wav`, when both are given) and its MP3. `counts` is (frames, missing, skipped);
    `rate` is the codec's, and only 3200 gives the Codec 2-only readings. Pass `playback_pcm` when a capture-timed
    WAV contains additional gaps between the decoded slots."""
    frames, missing, skipped = counts
    read = voice_levels.measure(pcm, slots, rate)
    if playback_pcm is not None:
        read["voice_s"] = len(playback_pcm) / voice_levels.RATE
        pcm = playback_pcm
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
        **{key: fsk4._clean(read[key], digits) for key, digits in rounding.items()},
        **marks,
        "voice_file": None,
        "voice_mp3_file": None,
    }
    if voice_t0_s is not None:
        values["voice_t0_s"] = voice_t0_s
    mp3_ready, mp3_why = mp3.available()
    mp3_note = None if mp3_ready else mp3_why
    if voice_dir is not None and n:
        voice_dir.mkdir(parents=True, exist_ok=True)
        name = f"k{n:02d}-voice.wav"
        write_wav(voice_dir / name, pcm, voice_levels.RATE)
        values["voice_file"] = f"{voice_dir.name}/{name}"
        if voice_t0_s is not None and playback_series is not None:
            playback_series.extend(playback_audio(np.asarray(pcm, "<i2"), voice_levels.RATE, voice_t0_s))
        if mp3_ready:
            try:
                (voice_dir / f"k{n:02d}-voice.mp3").write_bytes(mp3.encode(pcm, voice_levels.RATE))
                values["voice_mp3_file"] = f"{voice_dir.name}/k{n:02d}-voice.mp3"
            except Exception as error:  # noqa: BLE001  the WAV is enough: say why there is no MP3
                mp3_note = f"MP3 not made: {one_line(error)}"
    notes = frame_notes(frames, missing, skipped, capped, max_analysed_s=max_analysed_s)
    sentence = voice_levels.hint(read, marks)
    if sentence:
        notes.append(sentence)
    if mp3_note:
        notes.append(mp3_note)
    return values, notes


def playback_spectrogram(voice_dir: Path | None, values: dict, voice_map: dict) -> list[dict]:
    """Plot the same saved voice WAV the Inspector selects for this key-up."""
    if voice_dir is None:
        return []
    if len(voice_map["transmissions"]) >= 2 and voice_map.get("voice_timeline_file"):
        filename = voice_map["voice_timeline_file"]
        start = voice_map["voice_timeline_t0_s"]
    else:
        filename = values.get("voice_file")
        start = values.get("voice_t0_s")
    if not filename or start is None:
        return []
    with wave.open(str(voice_dir / Path(filename).name), "rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")
        return playback_audio(pcm, wav.getframerate(), start)


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return " ".join(lines[-1].split())[:200] if lines else ""


def decode(
    mode: str,
    setting: dict,
    frames_file: Path,
    n: int,
    voice_dir: Path | None,
    capped: bool,
    *,
    voice_t0_s: float | None = None,
    max_analysed_s: float = DEFAULT_MAX_ANALYSED_S,
    on_pcm: Callable[[np.ndarray], None] | None = None,
) -> tuple[dict, list[str]]:
    """Hand a key-up's frames file to the owner's decoder for `mode`. Returns (values, notes)."""
    who = {
        "voice_decoder": decoders.program_name(setting),
        "voice_decoder_sha256": decoders.program_sha256(setting),
    }
    try:
        decoded = decoders.run(setting, frames_file, mode)
        slots = decoded.slots
        missing = sum(slot is None for slot in slots)
        counts = (len(slots) - missing, missing, 0)
        values, notes = measure_voice(
            decoded.pcm,
            slots,
            RATES[mode],
            counts,
            n,
            voice_dir,
            capped,
            voice_t0_s=voice_t0_s,
            max_analysed_s=max_analysed_s,
        )
    except decoders.DecoderError as error:
        # The card's row already says why: the note adds what the decoder printed, or says it again when it printed nothing.
        note = f"The decoder's last error output: {_last_line(error.stderr)}" if error.stderr else str(error)
        return {"voice_decoded": False, "voice_reason": str(error), **who}, [note]
    except Exception as error:  # noqa: BLE001
        reason = f"The {decoders.MODES[mode]['label']} voice could not be read back: {one_line(error)}"
        return {"voice_decoded": False, "voice_reason": reason, **who}, [reason]
    if mode != "dmr":
        for key in CODEC2_VALUES:
            values.pop(key, None)
    if decoded.note:
        notes.append(decoded.note)
    if on_pcm is not None:
        on_pcm(decoded.pcm)
    return {**values, **who}, notes
