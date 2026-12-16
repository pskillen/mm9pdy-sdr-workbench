"""The two-level eye (fsk2 and the TEXT analysers): a clean 2-FSK burst has an open eye with its levels at the tones,
a noisy one is flagged unreliable, the helper is bounded, and the decodes are unchanged."""

from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_text_dsp import signal as text_signal
from workbench.analysis import text_results
from workbench.analysis.builtins import fsk2, text5rm, textk5
from workbench.dsp import eye2, fsk, text
from workbench.dsp.text_codec import seal_5rm, seal_k5
from workbench.profiles import resolve_profile

RATE = 48_000


def square(bitrate, *, noise=0.0, seed=1, tone=2200.0, offset=0.0):
    bits = fsk.bytes_to_bits(fsk.build_frame(44, 3), True)
    step = RATE / bitrate
    which = np.minimum((np.arange(round(len(bits) * step)) / step).astype(int), len(bits) - 1)
    wave = np.where(bits[which] == 1, tone, -tone) + offset
    return wave + np.random.default_rng(seed).normal(0, noise, len(wave)) if noise else wave


def audio(freq):
    return SimpleNamespace(core_freq=freq, rate=RATE, truncated_s=None)


@pytest.mark.parametrize("bitrate", [450, 1200])
def test_a_clean_burst_has_an_open_eye_with_levels_at_the_tones(bitrate):
    result = fsk2.run(audio(square(bitrate, noise=150.0, offset=100.0)), [resolve_profile("bk4819-2fsk@1")])
    values = result["values"]
    assert values["crc_ok"] is True
    assert values["level_low_hz"] == pytest.approx(-2100, abs=60)
    assert values["level_high_hz"] == pytest.approx(2300, abs=60)
    assert values["eye_open"] > 0.8 and values["eye_snr_db"] > 15
    assert values["decisions_reliable"] is True and values["decisions_reason"] is None
    raw, decoder = result["density"]
    assert (raw["name"], decoder["name"]) == ("raw", "decoder")
    assert len(raw["counts"]) == 96 and len(raw["counts"][0]) == 80
    assert [s["name"] for s in result["series"]] == ["histogram"]
    # The two tone rows are where the energy is: the middle of the eye (between the tones) is empty at the instant.
    counts = np.array(decoder["counts"])
    middle = int((0 - decoder["y0"]) / decoder["dy"]) + 5
    assert counts[middle - 3 : middle + 3, 40].sum() == 0
    assert counts[:, 40].sum() > 0


def test_a_noisy_burst_is_flagged_unreliable_in_plain_words(monkeypatch):
    # With this much noise the bit clock is lost, so the clock is given (as if a better capture had found it).
    noisy = square(450, noise=3000.0)
    eye = fsk2._eye(noisy, RATE, {"bit_rate": 450.0})
    assert eye["eye_snr_raw"] < 6
    monkeypatch.setattr(fsk2, "_eye", lambda freq, rate, info: eye)
    values = fsk2.run(audio(square(450)), [resolve_profile("bk4819-2fsk@1")])["values"]
    assert values["eye_snr_db"] < 6
    assert values["decisions_reliable"] is False
    assert "too closed to trust the symbol decisions" in values["decisions_reason"]
    assert "fitted tone levels" in values["decisions_reason"]


def test_a_burst_with_no_bit_clock_has_no_eye():
    result = fsk2.run(audio(np.zeros(5000)), [resolve_profile("bk4819-2fsk@1")])
    assert result.get("density") is None and "eye_open" not in result["values"]


def test_the_eye_is_bounded_however_long_the_key_up_is():
    freq = np.tile(square(1200), 40)  # about 30 s at 1200 Bd: over the symbol cap
    out = eye2.eyes({"raw": freq, "decoder": freq}, RATE / 1200)
    assert out["symbols"] <= eye2.MAX_SYMBOLS
    assert sum(sum(row) for row in out["density"][0]["counts"]) <= eye2.MAX_SYMBOLS * eye2.COLUMNS


def text_key(freq):
    return SimpleNamespace(text_scan=text.scan(freq), core_freq=freq, t0=0.0, a0=0, a1=len(freq), rate=RATE)


@pytest.mark.parametrize(
    ("module", "kind", "raw", "rate", "text_out"),
    [
        (text5rm, "5rm", seal_5rm("BAR", 0xE9, 0xD1), 450, "BAR"),
        (textk5, "k5", seal_k5("HELLO"), 1200, "HELLO"),
    ],
)
def test_text_analysers_keep_the_same_decode_and_add_an_eye(module, kind, raw, rate, text_out):
    freq = text_signal([(kind, raw)], rate=rate)
    result = module.run(text_key(freq))
    values, prefix = result["values"], module.NAME + "_"
    assert values[prefix + "text"] == text_out and values[prefix + "ok"] is True
    assert values[prefix + "eye_open"] > 0.8
    assert values[prefix + "level_low_hz"] == pytest.approx(-1800, abs=80)  # centre 300, deviation 2100
    assert values[prefix + "level_high_hz"] == pytest.approx(2400, abs=80)
    assert values[prefix + "decisions_reliable"] is True
    assert [d["name"] for d in result["density"]] == ["raw", "decoder"]
    assert result["table"]["columns"][0] == "t_s"  # the packet table is untouched
    assert set(text_results.EYE) <= {name.removeprefix(prefix) for name in module.VALUES}


def test_a_noisy_text_packet_is_flagged_unreliable():
    clean = text_signal([("5rm", seal_5rm("BAR", 0xE9, 0xD1))])
    packet = text.scan(clean)[0]
    noisy = clean + np.random.default_rng(3).normal(0, 12000, len(clean))
    eye = text_results.packet_eye(noisy, packet)
    assert eye is not None and eye["eye_snr_raw"] < 6
