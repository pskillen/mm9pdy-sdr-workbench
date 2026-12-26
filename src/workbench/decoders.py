"""The owner's own voice decoders: one argv list per mode in the workbench config, run once per key-up.

The workbench ships no decoder. `decoders.<mode>` in `config.json` (`MODES`: dmr, p25, nxdn, dpmr) names a program (an
absolute path) and its arguments; `{frames}` and `{wav}` inside any argument are replaced by the key-up's frames file
(docs/reference/dmr-frames.md, p25-frames.md, nxdn-frames.md, dpmr-frames.md) and the WAV the program must write (mono, 16-bit,
8000 Hz). The program runs with `shell=False`, no stdin, its output
kept to the last 4 KB of each stream, a timeout and a temporary directory as its working directory. Every failure is a
`DecoderError` with a plain reason; the caller turns it into `voice_decoded: false` and never fails the analysis.
"""

from __future__ import annotations

import functools
import hashlib
import os
import signal
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FRAMES = "{frames}"
WAV = "{wav}"
DEFAULT_TIMEOUT_S = 60
MAX_TIMEOUT_S = 600
TAIL_BYTES = 4096
WAV_RATE = 8000
MAX_WAV_BYTES = 64 * 2**20
RECORD = 10  # the frames file's record size: a status byte and 72 bits
FRAME_SAMPLES = 160  # 20 ms at 8 kHz
SETUP_HINT = "sdr-workbench decoder set dmr -- /path/to/program {frames} {wav}"
# Each mode: its name on the page, its frames file's record size (a status byte and the frame's bits), the frames
# `format` its description carries and the revision folder its frames and voice files are in.
MODES = {
    "dmr": {"label": "DMR", "record": RECORD, "format": "dmr-ambe72-v1", "folder": "dmr"},
    "p25": {"label": "P25", "record": 19, "format": "p25-imbe144-v1", "folder": "p25"},
    "nxdn": {"label": "NXDN", "record": 10, "format": "nxdn-ambe72-v1", "folder": "nxdn"},
    "dpmr": {"label": "dPMR", "record": 10, "format": "dpmr-ambe72-v1", "folder": "dpmr"},
}


def mode_of_format(name) -> str | None:
    """The mode whose frames file has this `format` name, or None."""
    return next((mode for mode, info in MODES.items() if info["format"] == name), None)


def setup_hint(mode: str) -> str:
    return f"sdr-workbench decoder set {mode} -- /path/to/program {{frames}} {{wav}}"


class DecoderError(Exception):
    """The decoder could not give a voice. `str()` is the plain reason; `stderr` is the end of its error output."""

    def __init__(self, reason: str, stderr: str = ""):
        super().__init__(reason)
        self.stderr = stderr


@dataclass
class Decoded:
    pcm: np.ndarray  # int16 at 8 kHz, exactly as the decoder wrote it
    slots: list[bytes | None]  # one per frame of the frames file: its payload bytes, None for an erasure
    wav: bytes  # the decoder's own WAV file
    stderr: str  # the last 4 KB of what it printed on stderr
    stdout: str = ""  # the last 4 KB of what it printed on stdout
    note: str | None = None  # set when the audio was cut or padded to line up with the frames


def validate(mode: str, value) -> dict:
    """The normalised `decoders.<mode>` setting `{"argv": [...], "timeout_s": n}`; every mode has the same shape.
    Raises ValueError, in plain words (an unknown mode too)."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode}: the modes are {', '.join(MODES)}")
    if not isinstance(value, dict):
        raise ValueError('must be a JSON object like {"argv": ["/path/to/program", "{frames}", "{wav}"]}')  # noqa: TRY004 - every problem is a ValueError to the caller
    for name in value:
        if name not in ("argv", "timeout_s"):
            raise ValueError(f"unknown key {name}")
    argv = value.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(item, str) and item for item in argv):
        raise ValueError("argv must be a list of non-empty strings: the program, then its arguments")
    if any("\0" in item for item in argv):
        raise ValueError("argv must not contain a NUL character")
    program = argv[0]
    if not os.path.isabs(program):
        raise ValueError(f"argv[0] must be an absolute path to the program, not {program!r}")
    if not os.path.isfile(program):
        raise ValueError(f"argv[0] ({program}) is not an existing file")
    if not os.access(program, os.X_OK):
        raise ValueError(f"argv[0] ({program}) is not executable")
    rest = argv[1:]
    for placeholder in (FRAMES, WAV):
        if not any(placeholder in item for item in rest):
            raise ValueError(f"an argument must contain {placeholder}, so the program is told where to read and write")
    timeout = value.get("timeout_s", DEFAULT_TIMEOUT_S)
    if type(timeout) not in (int, float) or not 0 < timeout <= MAX_TIMEOUT_S:
        raise ValueError(f"timeout_s must be a number of seconds above 0 and up to {MAX_TIMEOUT_S}")
    return {"argv": list(argv), "timeout_s": timeout}


def validate_dmr(value) -> dict:
    return validate("dmr", value)


def program_name(setting: dict) -> str:
    return os.path.basename(setting["argv"][0])


@functools.lru_cache(maxsize=8)
def _sha256(path: str, mtime_ns: int, size: int) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def program_sha256(setting: dict) -> str | None:
    """SHA-256 of the program file, so a result says what decoded it. None when it cannot be read."""
    path = setting["argv"][0]
    try:
        info = os.stat(path)
        return _sha256(path, info.st_mtime_ns, info.st_size)
    except OSError:
        return None


def read_frames(path: Path, record: int = RECORD) -> list[bytes | None]:
    """The frames file as one entry per 20 ms frame: its payload bytes (`record` less the status byte), or None for
    an erasure record. `record` is the mode's `MODES[mode]["record"]`."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise DecoderError(f"The frames file cannot be read: {error.strerror or error}") from None
    if not data or len(data) % record:
        raise DecoderError(f"The frames file is empty or not a whole number of {record}-byte records.")
    slots: list[bytes | None] = []
    for start in range(0, len(data), record):
        status = data[start]
        if status not in (0, 1):
            raise DecoderError("The frames file has a record with an unknown status byte.")
        slots.append(None if status == 1 else data[start + 1 : start + record])
    return slots


class _Tail(threading.Thread):
    """Reads a pipe to its end and keeps only the last `TAIL_BYTES` of it: nothing a decoder prints piles up."""

    def __init__(self, pipe):
        super().__init__(daemon=True)
        self.pipe = pipe
        self.kept = b""

    def run(self) -> None:
        try:
            while block := self.pipe.read(65536):
                self.kept = (self.kept + block)[-TAIL_BYTES:]
        except (OSError, ValueError):
            pass

    def text(self) -> str:
        return self.kept.decode("utf-8", errors="replace").strip()


def _describe(channels: int, width: int, rate: int) -> str:
    kind = {1: "mono", 2: "stereo"}.get(channels, f"{channels}-channel")
    return f"{kind}, {width * 8}-bit, {rate} Hz"


def _read_wav(path: Path, who: str, stderr: str) -> tuple[np.ndarray, bytes]:
    try:
        size = path.stat().st_size
    except OSError:
        raise DecoderError(f"{who} finished without writing the WAV file.", stderr) from None
    if size > MAX_WAV_BYTES:
        raise DecoderError(f"{who} wrote a WAV file over {MAX_WAV_BYTES >> 20} MB.", stderr)
    raw = path.read_bytes()
    try:
        with wave.open(str(path), "rb") as wav:
            channels, width, rate, count = wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()
            body = wav.readframes(count)
    except (wave.Error, EOFError):
        raise DecoderError(
            f"{who} wrote a file that is not a WAV the workbench can read: it must be mono, 16-bit, {WAV_RATE} Hz.",
            stderr,
        ) from None
    if (channels, width, rate) != (1, 2, WAV_RATE):
        got = _describe(channels, width, rate)
        raise DecoderError(f"{who} wrote a WAV that is {got}: it must be mono, 16-bit, {WAV_RATE} Hz.", stderr)
    if not body:
        raise DecoderError(f"{who} wrote a WAV with no audio in it.", stderr)
    return np.frombuffer(body, "<i2").astype(np.int16), raw


def _stop(process: subprocess.Popen) -> None:
    """Kill the decoder and anything it started (it runs in its own session)."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        process.kill()
    process.wait()


def run_dmr(setting: dict, frames: Path) -> Decoded:
    """`run` for a DMR frames file."""
    return run(setting, frames, "dmr")


def run(setting: dict, frames: Path, mode: str = "dmr") -> Decoded:
    """Run a mode's decoder on one frames file. Raises `DecoderError` with a plain reason for every way it can go wrong.
    The frames path is made absolute first: the decoder's working directory is a temporary folder. The audio comes back
    cut or padded to one 20 ms block per frame (`note` says so)."""
    argv = setting["argv"]
    if mode not in MODES:
        raise DecoderError(f"There is no voice decoder mode {mode}.")
    who = f"The {MODES[mode]['label']} voice decoder ({program_name(setting)})"
    frames = Path(frames).resolve()
    slots = read_frames(frames, MODES[mode]["record"])
    timeout = setting.get("timeout_s", DEFAULT_TIMEOUT_S)
    with tempfile.TemporaryDirectory(prefix="sdr-workbench-decoder-") as directory:
        wav = Path(directory).resolve() / "voice.wav"
        command = [argv[0], *(item.replace(FRAMES, str(frames)).replace(WAV, str(wav)) for item in argv[1:])]
        try:
            process = subprocess.Popen(
                command,
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=directory,
                start_new_session=True,
            )
        except OSError as error:
            raise DecoderError(f"{who} could not be started: {error.strerror or error}.") from None
        out, err = _Tail(process.stdout), _Tail(process.stderr)
        out.start()
        err.start()
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            _stop(process)  # also ends anything the decoder left running, so the pipes close
            out.join(2)
            err.join(2)
            process.stdout.close()
            process.stderr.close()
        stderr = err.text()
        if timed_out:
            raise DecoderError(f"{who} did not finish within {timeout:g} s and was stopped.", stderr)
        if process.returncode != 0:
            raise DecoderError(f"{who} exited with code {process.returncode}.", stderr)
        pcm, raw = _read_wav(wav, who, stderr)
    pcm, note = align(pcm, len(slots))
    return Decoded(pcm=pcm, slots=slots, wav=raw, stderr=stderr, stdout=out.text(), note=note)


def align(pcm: np.ndarray, frames: int) -> tuple[np.ndarray, str | None]:
    """`pcm` cut or padded with silence to exactly one 20 ms block per frame, so each block lines up with its frame.
    The note says what was done, or is None when the decoder's audio was already the right length."""
    want = frames * FRAME_SAMPLES
    if len(pcm) == want:
        return pcm, None
    have_s, want_s = len(pcm) / WAV_RATE, want / WAV_RATE
    if len(pcm) > want:
        return pcm[:want], f"The decoder's audio ({have_s:.2f} s) was cut to the {want_s:.2f} s the frames cover."
    padded = np.zeros(want, np.int16)
    padded[: len(pcm)] = pcm
    return (
        padded,
        f"The decoder's audio ({have_s:.2f} s) was padded with silence to the {want_s:.2f} s the frames cover.",
    )
