"""Key-up-scope built-in: a WAV clip of one key-up, written inside the revision. See audio.md."""

from __future__ import annotations

from pathlib import Path

from workbench.analysis.builtins.spectra import playback_audio
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.store import wav

NAME = "audio"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Writes a WAV clip of each key-up, with 200 ms of context either side, for the Inspector's player."
OPTIONS = ()
VALUES = {
    "clip": value(None, "File name of the key-up's WAV clip inside the revision's clips folder, such as k01.wav."),
    "duration_s": value("s", "Length of the clip, context included."),
    "rate": value("Hz", "Sample rate of the clip (48000)."),
    "start_s": value(
        "s",
        "Capture time of the clip's first sample; the key-up starts 0.2 s later when that much capture precedes it.",
    ),
}


def clip_name(n: int) -> str:
    return f"k{n:02d}.wav"


def run(n: int, audio: KeyAudio, clips_dir: Path) -> dict:
    """Write `clips_dir/k{n:02d}.wav` (mono, 48 kHz, the key-up with 200 ms of context either side)."""
    pcm = wav.to_pcm(audio.centred)
    name = clip_name(n)
    clips_dir.mkdir(parents=True, exist_ok=True)
    wav.write_wav(clips_dir / name, pcm, audio.rate)
    notes = []
    if audio.truncated_s is not None:
        notes.append(
            f"Key-up longer than {audio.truncated_s:.0f} s: the clip holds the first {audio.truncated_s:.0f} s."
        )
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={
            "clip": name,
            "duration_s": round(len(pcm) / audio.rate, 3),
            "rate": audio.rate,
            "start_s": audio.t0,
        },
        units=units(VALUES),
        series=playback_audio(pcm, audio.rate, audio.t0),
        notes=notes,
    )
