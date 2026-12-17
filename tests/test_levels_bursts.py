"""levels 1.3.0: a TDMA key-up (DMR: 27.5 ms on, 32.5 ms off) is measured over its bursts, not its gaps."""

import gzip
import json

import numpy as np
import pytest

from tests.conftest import FIXTURES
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
    assert levels.VERSION == "1.3.0" and "on_air_share" in levels.VALUES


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
    # The original readings with the re-centred offset (300.3 Hz instead of 300.5).
    assert {**values["1"]["values"], "on_air_share": None} == {
        "level_db": 39.9,
        "on_air_share": None,
        "snr_db": 43.5,
        "offset_hz": 300.3,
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


def test_a_noise_free_gap_still_reads_the_bursts(make_run, analyse):
    # At 45 dB the quantised gaps hold no noise: the dB trace's floor must not drag the threshold into the gaps.
    values = _values(make_run, analyse, _fm(_tdma, snr_db=45.0))
    assert values["peak_dev_hz"] == pytest.approx(DEVIATION_HZ, rel=0.02)
    assert values["on_air_share"] == pytest.approx(27.5 / 60, abs=0.03)


def test_dropouts_in_a_continuous_carrier_are_not_masked(make_run, analyse):
    # Four 60 ms dropouts: a transmitter fault. The click noise must still set the peak, as it did before 1.2.0.
    def dropouts(t):
        on = (t >= 0.5) & (t < 3.5)
        for start in (1.0, 1.7, 2.4, 3.0):
            on &= ~((t >= start) & (t < start + 0.060))
        return on

    values = _values(make_run, analyse, _fm(dropouts))
    assert values["on_air_share"] == 1.0
    assert values["peak_dev_hz"] > 10_000


def test_fading_and_am_are_not_bursts():
    blocks = np.arange(8000)  # 4 s of 0.5 ms blocks
    am = (1 + 0.9 * np.sin(2 * np.pi * 5 * blocks * 0.0005)) ** 2
    assert levels._burst_mask(am, 0, len(am)) == (None, 1.0)
    for seed in range(5):
        rng = np.random.default_rng(seed)
        # Rayleigh-style: a new complex Gaussian every 50 ms, interpolated between.
        fades = rng.normal(size=(2, len(blocks) // 100 + 2))
        amp = np.hypot(*(np.interp(blocks / 100, np.arange(fades.shape[1]), f) for f in fades))
        assert levels._burst_mask(amp**2, 0, len(blocks)) == (None, 1.0)


def test_irregular_gaps_are_not_bursts():
    rng = np.random.default_rng(3)
    runs = []
    for _ in range(40):
        runs += [np.full(int(rng.integers(20, 160)), 1.0), np.full(int(rng.integers(20, 160)), 1e-6)]
    assert levels._burst_mask(np.concatenate(runs), 0, sum(map(len, runs))) == (None, 1.0)


PINNED = {  # level_db, offset_demod_hz, peak_dev_hz, rms_dev_audio_hz: what levels 1.1.0 read on each committed capture
    "d890-take3-burst#1": [38.6, -47.8, 2192.1, 1235.1],
    "d890-take3-t5#1": [38.3, -59.7, 2113.7, 1303.43],
    "dm32-fault-short#1": [45.9, -108.7, 3909.6, 1852.71],
    "gd77-132456#1": [56.2, -324.9, 648.1, 75.27],
    "m17-154528-short#1": [55.7, -10.4, 3422.1, 1506.18],
    "m17-154528#1": [55.6, -113.6, 3134.7, 1198.41],
    "m17-155000-short#1": [23.9, -28.9, 3319.2, 1539.04],
    "m17-155000#1": [23.6, -63.7, 3321.4, 1557.68],
    "uv5r-131941#1": [49.9, 379.1, 357.3, 32.83],
    "uv5r-131941#2": [49.7, 362.6, 42.5, 2.23],
}


@pytest.mark.parametrize("name", sorted({key.split("#")[0] for key in PINNED}))
def test_the_stored_captures_read_what_they_read_before(make_run, analyse, name):
    meta = json.loads((FIXTURES / f"{name}.json").read_text())
    plain, packed = FIXTURES / f"{name}.u8", FIXTURES / f"{name}.u8.gz"
    iq = np.frombuffer(plain.read_bytes() if plain.exists() else gzip.decompress(packed.read_bytes()), np.uint8)
    folder = make_run(iq, sample_rate=meta["sample_rate"], offset_hz=meta["offset_hz"], name=name)
    for number, result in analyse(folder)[1].items():
        values = result["values"]
        got = [values[k] for k in ("level_db", "offset_demod_hz", "peak_dev_hz", "rms_dev_audio_hz")]
        assert got == PINNED[f"{name}#{number}"]
        assert values["on_air_share"] == 1.0
