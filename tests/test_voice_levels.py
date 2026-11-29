"""The voice level readings on synthetic decoded audio: the one -55 dBFS gate, the values, the flags and the hint."""

import numpy as np
import pytest

from tests.test_c2_fields import _frame
from workbench.dsp import voice

RATE = 8000


def tone(hz: float, dbfs: float, blocks: int) -> np.ndarray:
    n = blocks * voice.BLOCK
    amp = 10 ** (dbfs / 20) * 32768 * np.sqrt(2)
    return np.round(amp * np.sin(2 * np.pi * hz * np.arange(n) / RATE)).astype("<i2")


def frames(count: int, **kw) -> list[bytes]:
    return [_frame(kw.get("energy", 22), kw.get("lsp1", 5))] * count


def test_a_tone_reads_its_level_and_its_spectrum():
    out = voice.measure(tone(1000, -20, 20), frames(20), 3200)
    assert out["voice_rms_dbfs"] == pytest.approx(-20, abs=0.1)
    assert out["voice_active_share"] == 1.0 and out["voice_low_share"] < 0.02
    assert out["voice_s"] == pytest.approx(0.4) and out["voice_peak_dbfs"] == pytest.approx(-17, abs=0.1)
    assert voice.measure(tone(100, -20, 20), frames(20), 3200)["voice_low_share"] > 0.95


def test_the_gate_is_minus_55_dbfs_over_20_ms_blocks():
    loud, quiet, just_under = tone(1000, -30, 10), tone(1000, -60, 10), tone(1000, -56, 10)
    out = voice.measure(np.r_[loud, quiet], frames(20), 3200)
    assert out["voice_active_share"] == 0.5
    assert out["voice_rms_dbfs"] == pytest.approx(-30, abs=0.1)  # the quiet half does not pull the level down
    assert voice.measure(np.r_[loud, just_under], frames(20), 3200)["voice_active_share"] == 0.5
    assert voice.measure(np.r_[loud, tone(1000, -54, 10)], frames(20), 3200)["voice_active_share"] == 1.0


def test_made_up_silence_for_missing_frames_is_never_counted():
    pcm = np.r_[tone(1000, -20, 10), np.zeros(10 * voice.BLOCK, "<i2")]
    slots = [*frames(10), *[None] * 10]
    out = voice.measure(pcm, slots, 3200)
    assert out["voice_active_share"] == 1.0  # the fill is not a block of the audio that was heard
    assert out["voice_s"] == pytest.approx(0.4)  # but it is part of the decoded audio's length


def test_all_silence_has_no_level_and_is_silent():
    out = voice.measure(np.zeros(10 * voice.BLOCK, "<i2"), frames(10), 3200)
    assert out["voice_active_share"] == 0.0
    assert out["voice_rms_dbfs"] is None and out["voice_low_share"] is None and out["voice_peak_dbfs"] is None
    assert out["c2_energy_median"] is None and out["c2_lsp1_min_share"] is None
    assert voice.flags(out) == {"voice_silent": True, "voice_quiet": False, "voice_bass_heavy": False}


def test_the_codec_values_use_the_same_gate_and_the_median_and_min_share_are_over_the_kept_frames():
    pcm = np.r_[tone(1000, -20, 4), tone(1000, -70, 6)]  # the last six frames are silence by the gate
    slots = [_frame(20, 0), _frame(22, 0), _frame(24, 3), _frame(26, 0), *[_frame(2, 0)] * 6]
    out = voice.measure(pcm, slots, 3200)
    assert out["c2_energy_median"] == 23.0 and out["c2_lsp1_min_share"] == 0.75


def test_the_codec_values_are_null_at_1600():
    out = voice.measure(tone(1000, -20, 10), frames(5), 1600)
    assert out["c2_energy_median"] is None and out["c2_lsp1_min_share"] is None and out["voice_rms_dbfs"] is not None


def test_a_1600_codec_frame_is_two_blocks():
    pcm = np.r_[tone(1000, -20, 4), np.zeros(4 * voice.BLOCK, "<i2")]
    out = voice.measure(pcm, [b"\0" * 8, b"\0" * 8, None, None], 1600)
    assert out["voice_active_share"] == 1.0


def _flags(**kw):
    base = {"voice_active_share": 0.9, "voice_rms_dbfs": -20.0, "voice_low_share": 0.15}
    return voice.flags({**base, **kw})


def test_the_flags_sit_at_their_lines():
    assert not any(_flags().values())
    assert _flags(voice_active_share=0.049)["voice_silent"] and not _flags(voice_active_share=0.05)["voice_silent"]
    assert _flags(voice_rms_dbfs=-36.1)["voice_quiet"] and not _flags(voice_rms_dbfs=-36.0)["voice_quiet"]
    assert _flags(voice_low_share=0.71)["voice_bass_heavy"] and not _flags(voice_low_share=0.7)["voice_bass_heavy"]


def _hint(quiet=False, bass=False, energy=22.0, pinned=0.0):
    values = {"c2_energy_median": energy, "c2_lsp1_min_share": pinned}
    return voice.hint(values, {"voice_silent": False, "voice_quiet": quiet, "voice_bass_heavy": bass})


def test_the_hint_is_the_first_rule_that_applies():
    assert _hint() is None
    assert _hint(quiet=True, bass=True, energy=8, pinned=0.98).startswith(
        "Quiet and mostly bass, with the first LSP at its minimum in 98 % of frames: the microphone signal likely sits"
    )
    assert _hint(bass=True, pinned=0.9).startswith("Mostly bass, with the first LSP")
    assert _hint(pinned=0.9).startswith("With the first LSP")
    assert _hint(quiet=True, pinned=0.9).startswith("Quiet, with the first LSP")
    assert _hint(bass=True).startswith("Most of the energy is under 300 Hz")
    assert _hint(quiet=True).startswith("Quiet: the encoder got a weak microphone signal")
    assert _hint(energy=9.0) == "The encoder's energy is low (median 9 of 31): low microphone gain."
    assert _hint(energy=10.0) is None
    assert voice.hint({"c2_energy_median": None, "c2_lsp1_min_share": None}, _flags()) is None


def test_a_muted_microphone_has_its_own_hint():
    values = {"c2_lsp1_min_share": None, "c2_energy_median": None}
    marks = {"voice_silent": True, "voice_quiet": False, "voice_bass_heavy": False}
    assert voice.hint(values, marks) == "Nothing but silence was decoded: a muted microphone."
