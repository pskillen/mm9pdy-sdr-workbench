"""The decoded voice of a digital key-up whose frames the owner's own decoder reads (`decoders.<mode>` in the
workbench config): run it on the key-up's frames file and read what it wrote like M17 voice. One call for every mode
that hands over a frames file of its own (`dmr` in `fsk4`; `p25` and `nxdn` in their analysers).

    decode(mode, setting, frames_file, n, voice_dir, capped) -> (values, notes)

`mode` is a key of `decoders.MODES`; `setting` is the validated `decoders.<mode>` setting; `frames_file` is the
key-up's frames file; `n` is its key-up number and `voice_dir` the folder (the mode's revision folder) the voice
files `k{n:02d}-voice.wav` and `.mp3` are written to, or None to write none; `capped` says the key-up was longer than
the analysed length. The values are `values_declared(mode)`'s keys. Every failure is `voice_decoded` false with a plain
reason and a note, and never costs the key-up its other results.
"""

from __future__ import annotations

from pathlib import Path

from workbench import decoders
from workbench.analysis.declare import value

# voice_codec on each mode: the voice's bit rate, never 3200 (that one gives the Codec 2-only readings).
RATES = {"dmr": 2450, "p25": 7200, "nxdn": 2450}
CODECS = {"dmr": "AMBE+2", "p25": "IMBE", "nxdn": "AMBE+2"}
# The keys of `fsk4`'s voice values that only it declares: other modes' results leave them out.
FSK4_ONLY = ("voice_frames_skipped", "c2_energy_median", "c2_lsp1_min_share")

DECODER = "a voice decoder is set for the mode and the key-up has voice frames"
VOICE = "the voice was decoded"


def values_declared(mode: str) -> dict:
    """The `voice_*` values an analyser declares when it hands its frames to `decoders.<mode>`."""
    return {
        "voice_decoded": value(
            None,
            f"True when the voice was decoded to audio by the owner's own decoder (decoders.{mode}) and written.",
            DECODER,
        ),
        "voice_reason": value(None, "The plain reason the voice was not decoded, or null when it was.", DECODER),
        "voice_decoder": value(
            None, "The program name (the last part of argv[0]) of the decoder that was run, success or not.", DECODER
        ),
        "voice_decoder_sha256": value(
            None, "SHA-256 of that program's file. Null when the file could not be read.", DECODER
        ),
        "voice_codec": value("bit/s", f"The voice's codec rate ({CODECS[mode]}).", VOICE),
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
        "voice_mp3_file": value(None, "The decoded voice's MP3, or null without libmp3lame.", VOICE),
    }


def decode(
    mode: str, setting: dict, frames_file: Path, n: int, voice_dir: Path | None, capped: bool
) -> tuple[dict, list[str]]:
    """Hand a key-up's frames file to the owner's decoder for `mode`. Returns (values, notes)."""
    from workbench.analysis.builtins import fsk4  # here: fsk4 calls this too

    who = {
        "voice_decoder": decoders.program_name(setting),
        "voice_decoder_sha256": decoders.program_sha256(setting),
    }
    try:
        decoded = decoders.run(setting, frames_file, mode)
        slots = decoded.slots
        missing = sum(slot is None for slot in slots)
        counts = (len(slots) - missing, missing, 0)
        values, notes = fsk4._voiced(decoded.pcm, slots, RATES[mode], counts, n, voice_dir, capped)
    except decoders.DecoderError as error:
        # The card's row already says why: the note adds what the decoder printed, or says it again when it printed nothing.
        note = f"The decoder's last error output: {fsk4._last_line(error.stderr)}" if error.stderr else str(error)
        return {"voice_decoded": False, "voice_reason": str(error), **who}, [note]
    except Exception as error:  # noqa: BLE001
        reason = f"The {decoders.MODES[mode]['label']} voice could not be read back: {fsk4._one_line(error)}"
        return {"voice_decoded": False, "voice_reason": reason, **who}, [reason]
    if mode != "dmr":
        for key in FSK4_ONLY:
            values.pop(key, None)
    if decoded.note:
        notes.append(decoded.note)
    return {**values, **who}, notes
