"""levels 1.2.0: a TDMA key-up (DMR: 27.5 ms on, 32.5 ms off) is measured over its bursts, not its gaps."""

import numpy as np
import pytest

from workbench.analysis.builtins import levels
from workbench.sdk import synthetic

FS = 240_000
DEVIATION_HZ = 2500.0


def _fm(on_of_t, snr_db: float = 36.0, seed: int = 5) -> np.ndarray:
    """4 s of an 800 Hz tone at 2500 Hz deviation, carrier on where `on_of_t(t)`; elsewhere noise only."""
    t = np.arange(4 * FS) / FS
    f = DEVIATION_HZ * np.sin(2 * np.pi * 800 * t)
    return synthetic._fm_iq(f, on_of_t(t), 50_000.0, snr_db, np.random.default_rng(seed), FS)


def _tdma(t):
    return (t >= 0.5) & (t < 3.5) & (((t - 0.5) % 0.060) < 0.0275)


def _values(make_run, analyse, iq, name="run") -> dict:
    return analyse(make_run(iq, name=name))[1]["1"]["values"]


def test_bursts_read_their_own_deviation_not_the_gaps(make_run, analyse):
    values = _values(make_run, analyse, _fm(_tdma))
    assert values["peak_dev_hz"] == pytest.approx(DEVIATION_HZ, rel=0.02)
    assert values["rms_dev_audio_hz"] == pytest.approx(DEVIATION_HZ / np.sqrt(2), rel=0.02)
    assert abs(values["offset_demod_hz"]) < 20
    assert values["on_air_share"] == pytest.approx(27.5 / 60, abs=0.03)
    assert levels.VERSION == "1.2.0" and "on_air_share" in levels.VALUES


def test_a_noisy_gap_cannot_set_the_peak(make_run, analyse):
    # Over the gaps the discriminator is noise across the whole +/-24 kHz audio band: ~23 kHz before 1.2.0.
    values = _values(make_run, analyse, _fm(_tdma, snr_db=30.0, seed=11))
    assert values["peak_dev_hz"] < 3_000


def test_the_level_is_the_bursts_power_not_the_average_with_the_gaps(make_run, analyse):
    bursty = _values(make_run, analyse, _fm(_tdma))
    continuous = _values(make_run, analyse, _fm(lambda t: (t >= 0.5) & (t < 3.5)), "continuous")
    assert bursty["level_db"] == pytest.approx(continuous["level_db"], abs=0.5)
    assert continuous["on_air_share"] == 1.0


def test_a_continuous_keyup_is_unchanged(make_run, analyse):
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, fs=FS, seed=3)
    dead = synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, fs=FS, seed=4)
    values = analyse(make_run(np.concatenate([voice, dead])))[1]
    # The values levels 1.1.0 gave this scene, to their rounding.
    assert {**values["1"]["values"], "on_air_share": None} == {
        "level_db": 39.9,
        "on_air_share": None,
        "snr_db": 43.5,
        "offset_hz": 300.5,
        "offset_demod_hz": 301.1,
        "peak_dev_hz": 2560.7,
        "rms_dev_audio_hz": 1766.76,
        "silent": False,
        "clip_frac": 0.0,
        "length_s": 1.0,
    }
    assert values["2"]["values"]["peak_dev_hz"] == 138.9 and values["2"]["values"]["rms_dev_audio_hz"] == 6.17
    assert values["1"]["values"]["on_air_share"] == values["2"]["values"]["on_air_share"] == 1.0


def test_a_quiet_lead_in_is_not_mistaken_for_bursts():
    # A quiet stretch at one end of an otherwise continuous carrier has no interior gap: no mask.
    env = np.r_[np.full(20, 1e-6), np.full(80, 1.0)]
    assert levels._burst_mask(env, 0, 100) == (None, 1.0)
    # Bursts 55 blocks on, 65 off: masked and eroded.
    env = np.tile(np.r_[np.full(55, 1.0), np.full(65, 1e-6)], 10)
    mask, share = levels._burst_mask(env, 0, len(env))
    assert share == pytest.approx(55 / 120)
    # Each burst loses 1.5 ms at both ends, except that the array edge is not eroded.
    assert int(mask.sum()) == 10 * (55 - 2 * levels._ENV_ERODE) + levels._ENV_ERODE
