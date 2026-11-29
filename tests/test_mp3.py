"""MP3 of the decoded voice through the system libmp3lame. Tests that need the library skip cleanly without it; the
loader tests never need it. Nothing may start an external command (no ctypes.util.find_library)."""

import subprocess

import numpy as np
import pytest

from workbench.store import mp3

mp3_present = mp3.available()[0]
needs_lame = pytest.mark.skipif(not mp3.available()[0], reason="libmp3lame not installed")


def _tone(seconds=1.0):
    t = np.arange(int(8000 * seconds)) / 8000
    return (np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2")


@needs_lame
def test_a_tone_is_an_mpeg_2_layer_3_mono_file_at_16_khz():
    data = mp3.encode(_tone(), 8000)
    assert len(data) > 1000
    head = int.from_bytes(data[:4], "big")
    assert head >> 21 == 0x7FF  # frame sync
    assert (head >> 19) & 3 == 2  # MPEG version 2 (16 kHz)
    assert (head >> 17) & 3 == 1  # layer III
    assert (head >> 10) & 3 == 2  # 16 kHz
    assert (head >> 6) & 3 == 3  # mono


@needs_lame
def test_encoding_nothing_does_not_raise():
    assert isinstance(mp3.encode(np.zeros(0, "<i2"), 8000), bytes)


def test_a_missing_library_gives_the_plain_reason_and_encode_raises_it(monkeypatch):
    monkeypatch.setattr(mp3, "_try", lambda name: None)
    mp3.reset()
    try:
        assert mp3.available() == (False, mp3.MISSING)
        with pytest.raises(RuntimeError, match="libmp3lame"):
            mp3.encode(_tone(), 8000)
    finally:
        monkeypatch.undo()
        mp3.reset()


def test_finding_the_library_starts_no_external_command(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an external command was started")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    mp3.reset()
    try:
        mp3.available()
        if mp3.available()[0]:
            mp3.encode(_tone(0.2), 8000)
    finally:
        monkeypatch.undo()
        mp3.reset()


def test_a_library_without_the_calls_is_passed_over_for_the_next_candidate(monkeypatch):
    class Bare:  # loads, but has no lame_* symbols
        pass

    real = mp3._try
    seen = []

    def fake(name):
        seen.append(name)
        return Bare() if len(seen) == 1 else real(name)

    monkeypatch.setattr(mp3, "_try", fake)
    mp3.reset()
    try:
        assert mp3.available()[0] is mp3_present
        assert len(seen) > 1 or not mp3_present
    finally:
        monkeypatch.undo()
        mp3.reset()
