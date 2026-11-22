"""Key-up-scope built-in: a WAV clip of one key-up, written inside the revision. See audio.md."""

from __future__ import annotations

from pathlib import Path

from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.store import wav

NAME = "audio"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)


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
            "start_s": round(audio.t0, 3),
        },
        units={"duration_s": "s", "rate": "Hz", "start_s": "s"},
        notes=notes,
    )
