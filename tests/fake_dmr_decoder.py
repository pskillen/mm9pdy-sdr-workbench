"""A stand-in for the owner's DMR voice decoder: it reads a frames file and writes an 8 kHz mono WAV with one tone per
frame (the tone's pitch follows the frame's number) and silence for an erasure, so a test can see which block of the
audio belongs to which frame. It decodes nothing: it only honours the contract in docs/guide/voice-decoder.md.

Run as `fake_dmr_decoder.py MODE FRAMES WAV`. MODE is one of `ok`, `exit` (exit code 3 and a line on stderr),
`hang` (never finishes), `wrong-rate` (a 16 kHz WAV), `stereo`, `no-output` (exits 0, writes nothing), `garbage` (a file
that is not a WAV), `flood` (3 MB on stdout and on stderr, then a good WAV; bounded, never gigabytes),
`hang-child` (starts a `sleep` of its own, writes its pid to $FAKE_DECODER_PIDFILE, then hangs), `short` (half the audio) and `loud` (a tone near full scale, for level checks).
"""

import math
import struct
import sys
import time
import wave

RATE = 8000
BLOCK = 160


def frames(path: str, record: int = 10) -> list[int]:
    with open(path, "rb") as file:
        data = file.read()
    return [data[i] for i in range(0, len(data), record)]


def tone(index: int, amplitude: int = 8000, rate: int = RATE) -> list[int]:
    hz = 300 + 25 * (index % 60)
    return [round(amplitude * math.sin(2 * math.pi * hz * t / rate)) for t in range(rate // 50)]


def write(path: str, samples: list[int], rate: int = RATE, channels: int = 1) -> None:
    with wave.open(path, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def main(argv: list[str], record: int = 10) -> int:
    mode, source, target = argv[1:4]
    if mode == "exit":
        print("decoder says: no good", file=sys.stderr)
        return 3
    if mode == "hang":
        time.sleep(600)
        return 0
    if mode == "hang-child":
        import os
        import subprocess

        child = subprocess.Popen(["sleep", "600"])
        with open(os.environ["FAKE_DECODER_PIDFILE"], "w") as file:
            file.write(str(child.pid))
        time.sleep(600)
        return 0
    if mode == "no-output":
        return 0
    if mode == "garbage":
        with open(target, "wb") as file:
            file.write(b"this is not a wav file")
        return 0
    status = frames(source, record)
    if mode == "flood":
        for _ in range(48):
            sys.stdout.write("o" * 65535 + "\n")
            sys.stderr.write("e" * 65535 + "\n")
        sys.stdout.write("OUT-END\n")
        sys.stderr.write("ERR-END\n")
        sys.stdout.flush()
        sys.stderr.flush()
    if mode == "wrong-rate":
        write(target, [x for i, _ in enumerate(status) for x in tone(i, rate=16000)], rate=16000)
        return 0
    amplitude = 30000 if mode == "loud" else 8000
    samples: list[int] = []
    for index, kind in enumerate(status):
        samples += [0] * BLOCK if kind == 1 else tone(index, amplitude)
    if mode == "short":
        samples = samples[: len(samples) // 2]
    if mode == "stereo":
        write(target, [x for s in samples for x in (s, s)], channels=2)
        return 0
    print(f"decoded {len(status)} frames", file=sys.stderr)
    write(target, samples)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
