"""dsp/dmr.py on synthetic overs: SYNCs, kinds, counts, colour code, IDs, the LC's source and the BER parts."""

import numpy as np
import pytest

from tests.dmr_helpers import decode, flip
from workbench.sdk import synthetic


@pytest.fixture(scope="module")
def clean():
    return decode(synthetic.dmr_voice(8, src=2357910, dst=9, cc=1))


def letters(result):
    return "".join(b["letter"] if b["kind"] == "voice" else "-" for b in result["bursts"])


def test_a_clean_over_decodes_every_burst_with_no_errors(clean):
    assert clean["sync_found"] and clean["bursty"] and clean["period_symbols"] == 288
    assert len(clean["bursts"]) == 50  # header, 8 x A-F, terminator
    assert letters(clean) == "-" + "ABCDEF" * 8 + "-"
    assert [b["data_type"] for b in clean["bursts"] if b["kind"] == "data"] == [1, 2]
    assert clean["ber"][0] == 0 and clean["ber"][2] == 50
    assert clean["ber"][1] == 48 * 10 + 20 * 2 + 196 * 2 + 16 * 40 + 128 * 8 + 32 * 8
    assert clean["rate_hz"] == pytest.approx(4800.0, abs=0.01)
    assert len(clean["instants"]) == 50 * 132


def test_the_colour_code_and_ids_and_their_source(clean):
    assert clean["cc"] == 1 and clean["ccs_seen"] == 1
    assert clean["lc_from"] == "header" and clean["lc_ok"] is True
    lc = clean["lc"]
    assert (lc["call"], lc["src"], lc["dst"], lc["privacy"]) == ("group", 2357910, 9, False)
    assert clean["embedded_blocks"] == 8 and clean["embedded_ok"] == 8


def test_another_colour_code_and_a_private_call():
    result = decode(synthetic.dmr_voice(3, cc=7, src=2357910, dst=1234567, group=False))
    assert result["cc"] == 7
    assert (result["lc"]["call"], result["lc"]["src"], result["lc"]["dst"]) == ("private", 2357910, 1234567)


@pytest.mark.parametrize(
    ("header", "terminator", "source"),
    [(True, True, "header"), (False, True, "terminator"), (False, False, "embedded")],
)
def test_the_lc_comes_from_the_best_source_present(header, terminator, source):
    result = decode(synthetic.dmr_voice(4, header=header, terminator=terminator, src=77, dst=88))
    assert result["lc_from"] == source
    assert (result["lc"]["src"], result["lc"]["dst"]) == (77, 88)
    assert result["lc_ok"] is (source != "embedded")


@pytest.mark.parametrize(
    ("sync", "voice", "data"),
    [
        ("ms", "ms_voice", "ms_data"),
        ("bs", "bs_voice", "bs_data"),
        ("dm1", "dm1_voice", "dm1_data"),
        ("dm2", "dm2_voice", "dm2_data"),
    ],
)
def test_all_four_sync_families_are_found(sync, voice, data):
    result = decode(synthetic.dmr_voice(3, sync=sync))
    kinds = {b["sync"] for b in result["bursts"] if b["sync"]}
    assert kinds == {voice, data}
    assert len(result["bursts"]) == 20 and result["ber"][0] == 0


def test_continuous_mode_has_a_30_ms_burst_period():
    result = decode(synthetic.dmr_voice(4, period="continuous"))
    assert result["period_symbols"] == 144 and not result["bursty"]
    assert len(result["bursts"]) == 26 and result["ber"][0] == 0
    assert result["cc"] == 1 and result["lc_from"] == "header"


def test_injected_bit_errors_are_counted_per_part_exactly():
    bursts = synthetic.dmr_bursts(3, src=5, dst=6)
    # Burst order: 0 header, 1-6 first superframe (A-F), 7-12 second, 13-18 third, 19 terminator.
    bursts = flip(bursts, 1, 109)  # A: a SYNC bit (the low bit of a symbol, so the hit survives)
    bursts = flip(bursts, 0, 99)  # header: a slot type bit
    bursts = flip(bursts, 19, 3, 5)  # terminator: two payload bits in different rows and columns
    bursts = flip(bursts, 8, 109)  # second superframe's B: an EMB bit
    bursts = flip(bursts, 9, 8 + 108 + 3)  # C: a bit of its embedded LC row
    bursts = flip(bursts, 12, 108 + 9)  # F: a bit of the Null message
    result = decode(synthetic.dmr_voice(bursts=bursts))
    parts = result["ber_parts"]
    assert parts["sync"][0] == 1
    assert parts["slot_type"][0] == 1
    assert parts["bptc"][0] == 2
    assert parts["emb"][0] == 1
    assert parts["embedded_lc"][0] == 1
    assert parts["null_f"][0] == 1
    assert result["ber"][0] == 7
    assert result["lc_from"] == "header" and result["lc_ok"] is True


def test_the_ber_estimate_leaves_out_an_f_that_is_not_null():
    bursts = synthetic.dmr_bursts(2)
    bursts = flip(bursts, 6, *range(108 + 9, 108 + 9 + 12, 2))  # the first superframe's F carries something else
    result = decode(synthetic.dmr_voice(bursts=bursts))
    assert result["ber_parts"]["null_f"][1] == 32  # the other superframe's F still counts
    assert len(result["bursts"]) == 14  # but the burst itself is decoded


def test_a_dropped_burst_is_missing_from_its_superframe():
    result = decode(synthetic.dmr_voice(3, drop=(9,)))  # the second superframe's C
    assert letters(result) == "-" + "ABCDEF" + "AB" + "DEF" + "ABCDEF" + "-"
    assert result["embedded_blocks"] == 2  # that superframe's embedded LC is incomplete: not counted


def test_a_mic_leak_raises_the_estimate():
    tidy = decode(synthetic.dmr_voice(8, snr_db=40))
    leaky = decode(synthetic.dmr_voice(8, snr_db=40, audio_leak_hz=650, audio_tone_hz=800))
    assert tidy["ber"][0] == 0
    assert leaky["ber"][0] > 20
    assert leaky["ber"][0] / leaky["ber"][1] > tidy["ber"][0] / tidy["ber"][1]


def test_noise_alone_finds_nothing():
    result = decode(synthetic.noise(2.0))
    assert result["sync_found"] is False and result["bursts"] == [] and result["lc"] is None
    assert result["ber"] == (0, 0, 0)


def test_a_non_dmr_4fsk_signal_finds_no_sync():
    result = decode(synthetic.fsk4_burst(2.0, 0.3))
    assert result["sync_found"] is False


def test_vocoder_bits_are_the_burst_without_its_centre():
    bursts = synthetic.dmr_bursts(2, seed=9)
    result = decode(synthetic.dmr_voice(bursts=bursts))
    voice = [b for b in result["bursts"] if b["kind"] == "voice"]
    sent = [
        np.concatenate([bits[:108], bits[156:]])
        for label, packed in bursts
        if label in "ABCDEF"
        for bits in [np.unpackbits(np.frombuffer(packed, np.uint8))]
    ]
    assert len(voice) == len(sent) == 12
    for got, want in zip(voice, sent, strict=True):
        assert np.array_equal(got["vocoder"], want)


def test_sync_errors_are_read_at_the_payload_eye_even_when_another_phase_decodes_cleanly():
    from workbench.dsp import dmr

    # A voice burst with a perfect payload eye at the grid instant. One SYNC dibit is
    # wrong there, but three samples later the SYNC is perfect and the payload smeared.
    g = np.zeros(140 * dmr.SPS)
    first = 4 * dmr.SPS
    at = first + np.arange(132) * dmr.SPS
    payload = np.resize([-3, -1, 1, 3], 132)
    sync = dmr.sync_symbols("ms_voice")
    g[at] = payload
    g[at + 3] = payload + np.resize([0.6, -0.4, -0.6], 132)
    g[at[54:78] + 3] = g[at[54:78]] = sync
    g[at[54]] = sync[0] / 3
    hit = {"at": first + 54 * dmr.SPS, "sync": "ms_voice", "score": 1.0}
    result = dmr._inspect_grid(g, [hit])
    assert result["bursts"][0]["start"] == first + 3
    assert result["ber_parts"]["sync"] == (1, 48)


@pytest.mark.parametrize("usable", [True, False])
def test_slot_clock_counts_sync_even_when_payload_and_decode_prefer_another_phase(usable):
    from workbench.dsp import dmr

    first = 4 * dmr.SPS
    at = first + np.arange(132) * dmr.SPS
    g = np.zeros(140 * dmr.SPS)
    sync = dmr.sync_symbols("ms_voice")
    g[at + 2] = np.resize([-3, -1, 1, 3], 132)
    g[at[54:78] + 2] = sync
    if usable:
        # The slot line sees a different gain and DC and one outer level sent as an inner.
        g[at[54:78]] = 5 + 2 * sync
        g[at[54]] = 5 + 2 * sync[0] / 3
    hit = {"at": first + 54 * dmr.SPS, "sync": "ms_voice", "score": 1.0}
    result = dmr._inspect_grid(g, [hit])
    assert result["bursts"][0]["start"] == first + 2
    assert result["ber"] == ((1, 48, 1) if usable else (0, 0, 0))
