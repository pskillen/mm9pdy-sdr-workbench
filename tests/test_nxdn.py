"""The `nxdn` analyser and its decoder on synthetic calls built from the spec: the codes, the frames read back, both
rates, the gate, the reliability note, the frames file and the owner's decoder (a fake one)."""

from __future__ import annotations

import csv
import gzip
import io
import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import signal

from tests import reference_modulation as ref
from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, lab_capture, load, rev_dir
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import nxdn as analyser
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.dsp import nxdn
from workbench.sdk import synthetic
from workbench.store.export import build_results, keyups_csv

FS = 240_000
IQ = Path(__file__).parent / "fixtures" / "iq"
# The frame scrambler as an independent implementation tabulates it: 48 bytes XORed over the 384-bit frame.
SCRAMBLER_TABLE = bytes.fromhex(
    "00000082a0888a00a2a8828a820220088a20aaa28208228aaa0828882828000a02822028822aaa202280a88a08a0aa02"
)


def measure(tmp_path, iq, index=0, **options):
    """The analyser on the `index`th key-up detected in `iq`; `options` go to `run` (`n` is the key-up number)."""
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    return analyser.run(keyup_audio.load(det, det.keyups[index], path), **options)


def stream(frames) -> np.ndarray:
    rng = np.random.default_rng(9)
    return np.concatenate([rng.integers(0, 4, 40), *(dibits for _, dibits in frames), rng.integers(0, 4, 40)])


# --- the codes ------------------------------------------------------------------------------------------------------


def test_the_scrambler_is_the_published_table():
    bits = np.unpackbits(np.frombuffer(SCRAMBLER_TABLE, np.uint8))
    assert len(bits) == 384 and not bits[:20].any() and not bits[1::2].any()  # only each symbol's first bit turns
    assert (bits[20::2] == nxdn.SCRAMBLER).all()


def test_the_sync_word_interleaves_and_crcs():
    assert [nxdn.DIBIT_SYMBOL[2 * a + b] for a, b in nxdn.FSW_BITS.reshape(10, 2)] == [
        -3,
        1,
        -3,
        3,
        -3,
        -3,
        3,
        3,
        -1,
        3,
    ]
    assert nxdn.SACCH_INTERLEAVE[:13].tolist() == [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 1]
    assert nxdn.FACCH1_INTERLEAVE[:17].tolist() == [0, 9, 18, 27, 36, 45, 54, 63, 72, 81, 90, 99, 108, 117, 126, 135, 1]
    assert sorted(nxdn.SACCH_INTERLEAVE.tolist()) == list(range(60))
    assert sorted(nxdn.FACCH1_INTERLEAVE.tolist()) == list(range(144))
    assert nxdn.crc(np.zeros(26, np.uint8), 6) != 0  # the register starts at all ones
    info = np.random.default_rng(1).integers(0, 2, 80, dtype=np.uint8)
    on_air = nxdn.facch1_encode(info)
    assert len(on_air) == 144 and len(nxdn.sacch_encode(info[:26])) == 60
    on_air[[3, 50, 100]] ^= 1
    decoded, ok, errors = nxdn._decode(on_air, 12, nxdn.FACCH1_PATTERN, nxdn.FACCH1_INTERLEAVE)
    assert ok and (decoded == info).all() and errors == 3


def test_the_lich_has_even_parity_over_its_top_four_bits():
    bits = nxdn.lich_bits(2, 2, 3, False)  # RDCH, superframe SACCH, both halves voice, inbound
    assert bits[1::2].all() and nxdn._int(bits[0::2]) == 0b10101100
    assert nxdn._int(nxdn.lich_bits(2, 0, 0, True)[0::2]) == 0b10000011


# --- frames ---------------------------------------------------------------------------------------------------------


def test_a_call_reads_back_what_was_encoded():
    frames = nxdn.build_call(2, ran=5, src=4321, dst=77)
    assert [label for label, _ in frames] == ["H", *"VVVVVVVV", "R"] and all(len(d) == 192 for _, d in frames)
    found = nxdn.inspect(stream(frames))
    assert len(found["frames"]) == found["slots"] == 10 and found["ran"] == 5 and found["rans_seen"] == 1
    assert found["ber"][0] == 0 and dict(found["messages"]) == {"VCALL": 2, "TX_REL": 2}
    call = found["call"]
    assert (call["call"], call["src"], call["dst"], call["cipher"], call["from"]) == (
        "group",
        4321,
        77,
        "none",
        "facch1",
    )
    assert [sum(v is not None for v in f["voice"]) for f in found["frames"]] == [0, 4, 4, 4, 4, 4, 4, 4, 4, 0]
    assert found["frames"][1]["lich"] == {"ok": True, "rf": "RDCH", "function": 2, "option": 3, "outbound": False}


def test_the_call_is_put_together_from_the_sacch_when_no_facch1_is_heard():
    frames = nxdn.build_call(2, src=999, dst=12, individual=True, cipher=3, key=9, header=False, release=False)
    call = nxdn.inspect(stream(frames))["call"]
    assert call["from"] == "sacch"
    assert (call["call"], call["src"], call["dst"], call["cipher"], call["key"]) == ("individual", 999, 12, "aes", 9)


def test_bit_errors_are_corrected_and_counted_and_noise_has_no_grid():
    dibits = stream(nxdn.build_call(2, src=4321, dst=77))
    rng = np.random.default_rng(4)
    hit = rng.choice(len(dibits), 30, replace=False)
    dibits[hit] ^= rng.integers(1, 4, 30)
    found = nxdn.inspect(dibits)
    assert found["call"]["src"] == 4321 and found["ber"][0] > 0
    assert nxdn.inspect(rng.integers(0, 4, 20_000)) is None


# --- the analyser ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("rate", "baud", "outer"), [(48, 2400, 1050), (96, 4800, 2400)])
def test_a_clean_call_at_each_rate(tmp_path, rate, baud, outer):
    result = measure(
        tmp_path,
        synthetic.nxdn_voice(3, rate=rate, ran=7, offset_hz=200, mode=2 if rate == 96 else 0),
        n=1,
        frames_dir=tmp_path / "nxdn",
    )
    v = result["values"]
    assert v["nxdn_rate"] == rate and v["symbol_rate_hz"] == pytest.approx(baud, abs=1)
    assert v["nominal_outer_hz"] == outer and v["outer_hz"] == pytest.approx(outer, rel=0.03)
    assert v["ratio"] == pytest.approx(1 / 3, abs=0.02) and v["eye_open"] > 0.6 and v["decisions_reliable"]
    assert v["carrier_offset_hz"] == pytest.approx(200, abs=80)
    assert v["nxdn_frames"] == v["nxdn_frames_expected"] == 14 and v["nxdn_ran"] == 7
    assert (v["nxdn_rf_channel"], v["nxdn_direction"]) == ("RDCH", "inbound")
    assert (v["nxdn_call"], v["nxdn_src"], v["nxdn_dst"], v["nxdn_cipher"]) == ("group", 1234, 100, "none")
    assert v["nxdn_messages"] == {"TX_REL": 2, "VCALL": 2} and v["ber_est"] == 0
    assert [d["name"] for d in result["density"]] == ["raw", "nxdn"]
    assert len(result["density"][0]["counts"][0]) == 80
    assert all(d["x0"] == -1.0 and d["dx"] == 1 / 40 for d in result["density"])
    assert v["nxdn_voice_frames"] == 48 and "voice_decoded" not in v
    described = json.loads((tmp_path / "nxdn" / "1.json").read_text())
    assert described["format"] == "nxdn-ambe72-v1" and described["frames"] == 48 and described["erasures"] == 0
    assert described["rate"] == rate


@pytest.mark.parametrize("rate", [48, 96])
def test_receive_filter_recovers_a_weak_clock_at_both_rates(tmp_path, rate):
    result = measure(tmp_path, synthetic.nxdn_voice(5, rate=rate, snr_db=18))
    v = result["values"]
    assert v["symbol_line"] < 10 and v["nxdn_rate"] == rate
    assert v["nxdn_frames"] == v["nxdn_frames_expected"] == v["nxdn_sacch_ok"] == 22


def test_the_frames_file_holds_the_descrambled_voice_bits(tmp_path):
    rng = np.random.default_rng(11)
    voice = rng.integers(0, 2, (2, 144), dtype=np.uint8)
    sacch = nxdn.sacch_encode(np.concatenate([nxdn._bits(0, 2), nxdn._bits(1, 6), np.zeros(18, np.uint8)]))
    # the first half is a FACCH1 (option 1), so only the second half is voice
    stolen = nxdn.frame_dibits(
        nxdn.lich_bits(2, 2, 1, False), sacch, (nxdn.facch1_encode(nxdn.message(0x01, src=5, dst=6)), voice[1])
    )
    full = nxdn.frame_dibits(nxdn.lich_bits(2, 2, 3, False), sacch, (voice[0], voice[1]))
    frames = [("V", full), ("V", stolen), ("V", full), ("V", full)]
    measure(tmp_path, synthetic.nxdn_voice(frames=frames, drop=(2,), plain_rrc=True), n=1, frames_dir=tmp_path / "nxdn")
    data = (tmp_path / "nxdn" / "1.frames").read_bytes()
    records = [data[i : i + 10] for i in range(0, len(data), 10)]
    assert len(records) == 16
    sent = [np.packbits(voice[h][72 * k : 72 * k + 72]).tobytes() for h in (0, 1) for k in (0, 1)]
    assert [r[1:] for r in records[:4]] == sent and all(r[0] == 0 for r in records[:4])
    assert [r[0] for r in records[4:8]] == [1, 1, 0, 0] and records[6][1:] == sent[2]  # the FACCH1 half is erasures
    assert all(r == b"\x01" + bytes(9) for r in records[8:12])  # the frame that was lost
    assert [r[1:] for r in records[12:]] == sent
    described = json.loads((tmp_path / "nxdn" / "1.json").read_text())
    assert (described["frames"], described["erasures"], described["rate"], described["frame_ms"]) == (16, 6, 48, 20)
    assert 0 < described["t0"] < 0.6  # the first frame's sync word, after the noise lead-in


def test_low_deviation_shows_against_the_nominal(tmp_path):
    v = measure(tmp_path, synthetic.nxdn_voice(2, outer_hz=900))["values"]
    assert v["outer_vs_nominal_pct"] == pytest.approx(-14.3, abs=2) and v["ratio"] == pytest.approx(1 / 3, abs=0.02)
    assert v["decisions_reliable"] is True and v["nxdn_frames"] == v["nxdn_frames_expected"]


def closed_eye_call() -> np.ndarray:
    """An NXDN48 call from a transmitter whose modulator blocks DC (a 180 Hz high-pass after the NXDN pulse): some
    frame sync words are still found, but the levels wander and the eye closes. Plain noise cannot do this here: the
    gate's 2400 Bd clock line drowns before the eye closes."""
    frames = synthetic.nxdn_frames(3, seed=8)
    rng = np.random.default_rng(3)
    dibits = np.concatenate([rng.integers(0, 4, 24), *(d for _, d in frames), rng.integers(0, 4, 24)])
    high_pass = signal.firwin(4001, 180, fs=192_000, pass_zero=False)
    taps = signal.fftconvolve(nxdn.tx_taps(80), high_pass, "full")
    return synthetic._symbols_iq(nxdn.DIBIT_SYMBOL[dibits], taps, 1050.0, sps=80, seed=8, snr_db=35.0)


def test_a_closed_eye_says_its_decisions_are_not_trusted(tmp_path):
    result = measure(tmp_path, closed_eye_call())
    v = result["values"]
    assert v["nxdn_rate"] == 48 and v["decisions_reliable"] is False and "too closed" in v["decisions_reason"]
    assert "outer_vs_nominal_pct" not in v and v["decisions_reason"] in result["notes"]
    assert 0 < v["nxdn_frames"] < v["nxdn_frames_expected"] and v["ber_est"] > 0.005
    assert any("Missing frames are outside the estimate" in note for note in result["notes"])


@pytest.mark.parametrize(
    ("scene", "reason"),
    [
        ("fm", analyser.NO_CLOCK),
        ("m17", analyser.NO_SYNC),  # a 4800 Bd clock, but no NXDN frame
        ("p25", analyser.NO_SYNC),
        ("dmr", analyser.NO_CLOCK),  # one slot of a TDMA burst: the clock line stays under 10
        ("dead", analyser.NO_CLOCK),
        ("noise", analyser.NO_CLOCK),
    ],
)
def test_the_gate_turns_other_modes_away(tmp_path, scene, reason):
    rng = np.random.default_rng(5)
    quiet, loud = rng.normal(0, 1, (2, FS // 2)), rng.normal(0, 30, (2, FS))
    iq = {
        "fm": lambda: synthetic.fm_voice(1.0),
        "m17": lambda: lab_capture("ideal"),
        "p25": lambda: synthetic.p25_voice(1),
        "dmr": lambda: synthetic.dmr_voice(3),
        "dead": lambda: synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4),
        "noise": lambda: synthetic.to_u8(
            np.concatenate([quiet[0] + 1j * quiet[1], loud[0] + 1j * loud[1], quiet[0] + 1j * quiet[1]])
        ),
    }[scene]()
    result = measure(tmp_path, iq)
    assert isinstance(result, Skipped) and result.reason == reason, result


# --- voice and a run ------------------------------------------------------------------------------------------------


def test_the_owners_decoder_decodes_the_voice(tmp_path):
    decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, name="fake-nxdn"), 30))
    result = measure(
        tmp_path,
        synthetic.nxdn_voice(2),
        n=1,
        frames_dir=tmp_path / "nxdn",
        voice_dir=tmp_path / "nxdn",
        decoder=decoder,
    )
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_codec"] == 2450 and v["voice_decoder"] == "fake-nxdn"
    assert v["voice_frames"] == 32 and v["voice_frames_missing"] == 0 and v["voice_s"] == pytest.approx(0.64)
    assert v["voice_file"] == "nxdn/k01-voice.wav" and (tmp_path / "nxdn" / "k01-voice.wav").is_file()


def test_a_failing_decoder_leaves_the_rest_of_the_result(tmp_path):
    decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, "exit"), 30))
    v = measure(tmp_path, synthetic.nxdn_voice(2), n=1, frames_dir=tmp_path / "nxdn", decoder=decoder)["values"]
    assert v["voice_decoded"] is False and "NXDN voice decoder" in v["voice_reason"] and v["nxdn_src"] == 1234


@pytest.mark.parametrize(("rate", "mode"), [(48, 0), (96, 2)])
def test_a_ciphered_call_is_held_back_and_one_whose_cipher_was_not_read_is_decoded(tmp_path, rate, mode):
    decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, name="fake-nxdn"), 30))
    secret = measure(
        tmp_path,
        synthetic.nxdn_voice(2, rate=rate, mode=mode, cipher=2),
        n=1,
        frames_dir=tmp_path / "secret",
        voice_dir=tmp_path / "secret",
        decoder=decoder,
    )
    v = secret["values"]
    assert v["nxdn_cipher"] == "des" and v["voice_decoded"] is False and "encrypted" in v["voice_reason"]
    assert (tmp_path / "secret" / "1.frames").is_file() and not (tmp_path / "secret" / "k01-voice.wav").exists()
    assert any("encrypted (des)" in note for note in secret["notes"])
    without = measure(
        tmp_path, synthetic.nxdn_voice(2, rate=rate, mode=mode, cipher=2), n=1, frames_dir=tmp_path / "plain"
    )
    assert "voice_decoded" not in without["values"] and any("encrypted" in note for note in without["notes"])
    # No VCALL heard (no header, each superframe lost a SACCH): only the TX_REL names the call, without a cipher.
    frames = synthetic.nxdn_frames(2, mode=mode, cipher=2, header=False)
    unread = measure(
        tmp_path,
        synthetic.nxdn_voice(rate=rate, frames=frames, drop=(0, 4)),
        n=1,
        frames_dir=tmp_path / "unread",
        voice_dir=tmp_path / "unread",
        decoder=decoder,
    )
    u = unread["values"]
    assert u["nxdn_cipher"] is None and u["nxdn_call_from"] == "facch1" and u["nxdn_src"] == 1234
    assert u["voice_decoded"] is True and (tmp_path / "unread" / "k01-voice.wav").is_file()


def test_nxdn96_half_rate_preserves_vch_and_fills_only_lost_voice_slots(tmp_path):
    rng = np.random.default_rng(11)
    voice = rng.integers(0, 2, (5, 4, 72), dtype=np.uint8)
    sacch = nxdn.sacch_encode(np.zeros(26, np.uint8))
    lich = nxdn.lich_bits(2, 2, 3, False)
    header, release = synthetic.nxdn_frames(0, mode=2)
    frames = []
    for vch in voice:
        left, right = vch.reshape(2, 144)
        frames.extend([header, ("V", nxdn.frame_dibits(lich, sacch, (left, right)))])
    frames.append(release)
    decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, name="fake-nxdn"), 30))
    folder = tmp_path / "nxdn"
    result = measure(
        tmp_path,
        synthetic.nxdn_voice(rate=96, frames=frames, drop=(5, 6)),  # one voice frame and one FACCH1
        n=1,
        frames_dir=folder,
        voice_dir=folder,
        decoder=decoder,
    )
    expected = b"".join(
        b"\x01" + bytes(9) if index == 2 else b"\x00" + packed.tobytes()
        for index, frame in enumerate(np.packbits(voice, axis=-1))
        for packed in frame
    )
    assert (folder / "1.frames").read_bytes() == expected
    described = json.loads((folder / "1.json").read_text())
    assert (described["frames"], described["erasures"], described["rate"], described["frame_ms"]) == (20, 4, 96, 20)
    assert described["format"] == "nxdn-ambe72-v1"
    assert described["t0"] == pytest.approx(0.045, abs=0.01)  # after the first 40 ms FACCH1 frame
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_codec"] == 2450 and v["nxdn_voice_frames"] == 20
    assert v["voice_frames"] == 16 and v["voice_frames_missing"] == 4 and v["voice_s"] == pytest.approx(0.4)
    assert (folder / "k01-voice.wav").is_file()


def test_nxdn96_full_rate_gets_a_note_and_no_frames_or_decoder_run(tmp_path):
    decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, name="fake-nxdn"), 30))
    folder = tmp_path / "nxdn"
    result = measure(
        tmp_path, synthetic.nxdn_voice(2, rate=96), n=1, frames_dir=folder, voice_dir=folder, decoder=decoder
    )
    v = result["values"]
    assert v["nxdn_rate"] == 96 and "nxdn_voice_frames" not in v and "voice_decoded" not in v
    assert not folder.exists() or not any(folder.iterdir())
    assert any("NXDN96 full-rate voice" in note for note in result["notes"])


def test_dm32_nxdn96_matches_the_independent_voice_extraction(tmp_path):
    """The cut starts before key-up 5. Its 40 records match records 0–39 of the independent extraction's
    nxdn96-185047-k05.frames. The SHA-256 below is over those first 400 bytes of the 1,600-byte reference."""
    name = "nxdn96-dm32-short"
    spec = json.loads((IQ / f"{name}.json").read_text())
    iq = np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8)
    run = analyse_to(tmp_path, iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"], only="nxdn")
    values = load(run, "nxdn/k01.json")["values"]
    assert values["nxdn_rate"] == 96 and values["nxdn_voice_frames"] == 40
    sidecar = load(run, "nxdn/1.json")
    assert sidecar["format"] == "nxdn-ambe72-v1" and sidecar["erasures"] == 0 and sidecar["rate"] == 96
    data = (rev_dir(run) / "nxdn" / "1.frames").read_bytes()
    assert len(data) == 400
    assert sha256(data).hexdigest() == "864cd06eda446b363726c8b8b7ab280831e03583854b5010c54810a4b6534769"


# --- the filter pair and the transmit shape (TS 1-A sections 3.4 to 3.6) ----------------------------------------------


@pytest.mark.parametrize("plain", [False, True])
@pytest.mark.parametrize("sps", [80, 40])
def test_transmit_and_receive_pulses_are_a_nyquist_pair(sps, plain):
    chain = signal.fftconvolve(nxdn.tx_taps(sps, plain=plain), nxdn.rx_taps(sps, plain=plain))
    centre = int(chain.argmax())
    assert chain[centre] == pytest.approx(1.0, abs=1e-6)
    assert np.abs(chain[centre + sps * np.arange(1, 6)]).max() < 0.02  # no ISI at the other symbol instants
    assert nxdn.rx_taps(sps, plain=plain).sum() == pytest.approx(1.0)  # DC gain 1


def test_the_spec_pulse_puts_the_sinc_on_transmit_and_the_inverse_sinc_on_receive():
    """The spec transmit pulse read through plain RRC reads 0.865 and a plain-RRC transmitter read through the spec
    receive filter reads 1.152: the reverse of P25's pair."""
    sps = 80
    spec_tx, plain_tx = nxdn.tx_taps(sps), nxdn.tx_taps(sps, plain=True)
    spec_rx, plain_rx = nxdn.rx_taps(sps), nxdn.rx_taps(sps, plain=True)
    assert signal.fftconvolve(spec_tx, plain_rx).max() == pytest.approx(0.865, abs=0.02)
    assert signal.fftconvolve(plain_tx, spec_rx).max() == pytest.approx(1.152, abs=0.02)


def test_the_spec_transmit_pulse_gives_the_reference_tone_of_section_3_6():
    """+3 +3 -3 -3 repeating peaks at 4/pi of the nominal outer deviation (1337 Hz at 1050) with the sinc on
    transmit. The exact value is 1336.9 Hz; ours reads 1354 Hz because the pulse is cut at +/-8 symbols and scaled to
    read 1 through the receive filter, which lifts the transmit gain by about 0.8 %. Plain RRC would give 1505 Hz."""
    sps = 80
    for plain, expect in ((False, 4 / np.pi * 1050), (True, 1505)):
        up = np.zeros(160 * sps)
        up[::sps] = np.tile([3, 3, -3, -3], 40) * 350.0
        wave = signal.fftconvolve(up, nxdn.tx_taps(sps, plain=plain))
        middle = wave[len(wave) // 2 - 4 * sps : len(wave) // 2 + 4 * sps]
        assert middle.max() == pytest.approx(expect, abs=20)


def load_fixture(name):
    spec = json.loads((IQ / f"{name}.json").read_text())
    return np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8), spec


def test_the_d890_nxdn48_capture_decodes_through_the_spec_filter(tmp_path):
    """Hardware, not our own model: a 4 s cut of the owner's AT-D890UV NXDN48 key-up. Through the old (swapped)
    filter this read 772 Hz outer and lost frames; through the spec's it is 1006 Hz outer (-4 %), every frame at
    BER 0, and the eye matches spec shaping."""
    iq, spec = load_fixture("nxdn48-d890-short")
    run = analyse_to(tmp_path, iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"])
    row = load(run, "summary.json")["keyups"][0]
    assert "analyse_as" not in row and row["decode_mode"]["mode"] == row["eye"]["eye_mode"] == "nxdn"
    v = load(run, "nxdn/k01.json")["values"]
    assert v["nxdn_rate"] == 48 and v["nxdn_frames"] == v["nxdn_frames_expected"] == 38 and v["ber_est"] == 0
    assert v["nxdn_sacch_ok"] == 38
    assert v["outer_hz"] == pytest.approx(1006, rel=0.05) and v["inner_hz"] == pytest.approx(333, rel=0.05)
    assert v["eye_snr_db"] > 15 and v["decisions_reliable"]
    assert v["nxdn_shaping"] == "spec" and v["nxdn_standard_read"] is True and "nxdn_decode_view" not in v
    assert v["plain_rrc_eye_snr_db"] < v["eye_snr_db"] - 5 and v["plain_rrc_outer_hz"] < v["outer_hz"]
    assert (v["plain_rrc_frames"], v["plain_rrc_ber_errors"]) == (38, 0)


def test_the_dm32_nxdn96_capture_is_plain_rrc_and_is_still_read_through_the_standard_filter(tmp_path):
    """The DM-32UV sends plain RRC, off standard: the headline stays the standard view (so the deviation reads high)
    and so does every frame, check and error figure. Plain RRC is the comparison beside them."""
    iq, spec = load_fixture("nxdn96-dm32-short")
    run = analyse_to(tmp_path, iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"], only="nxdn")
    result = load(run, "nxdn/k01.json")
    v = result["values"]
    assert v["nxdn_frames"] == v["nxdn_frames_expected"] == 21 and v["ber_est"] == 0
    assert v["nxdn_shaping"] == "plain_rrc" and v["nxdn_standard_read"] is True and "nxdn_decode_view" not in v
    assert v["eye_snr_db"] < 12 and v["outer_vs_nominal_pct"] > 15  # the headline is the standard view
    assert v["plain_rrc_eye_snr_db"] > 20 and v["plain_rrc_outer_hz"] == pytest.approx(2562, rel=0.03)
    assert (v["plain_rrc_frames"], v["plain_rrc_sacch_ok"], v["plain_rrc_ber_errors"]) == (21, 21, 0)
    assert analyser.PLAIN_NOTE in result["notes"] and analyser.DECODE_NOTE in result["notes"]


def test_a_spec_call_is_read_as_spec_and_a_plain_rrc_call_as_plain_rrc(tmp_path):
    spec = measure(tmp_path, synthetic.nxdn_voice(3, ran=7))["values"]
    plain = measure(tmp_path, synthetic.nxdn_voice(3, ran=7, plain_rrc=True))["values"]
    assert spec["nxdn_shaping"] == "spec" and spec["nxdn_standard_read"] is True
    assert spec["outer_hz"] == pytest.approx(1050, rel=0.03) and spec["nxdn_frames"] == 14
    assert plain["nxdn_shaping"] == "plain_rrc" and plain["nxdn_standard_read"] is True
    assert plain["plain_rrc_outer_hz"] == pytest.approx(1050, rel=0.03) and plain["nxdn_frames"] == 14
    assert plain["outer_vs_nominal_pct"] > 5  # the spec view reads a plain-RRC transmitter high (x1.15)


def test_a_plain_rrc_nxdn48_transmitter_reports_the_standard_filters_errors_not_the_better_looking_ones(
    tmp_path, monkeypatch
):
    """The bench rule: no figure comes from the filter that happens to look best. A plain RRC NXDN48 transmitter
    reads clean through plain RRC and costs real errors through the standard receive filter: the result reports the
    standard ones, and keeps plain RRC as a labelled comparison."""
    reads = []
    real = nxdn.inspect
    monkeypatch.setattr(nxdn, "inspect", lambda dibits: reads.append(real(dibits)) or reads[-1])
    result = measure(tmp_path, synthetic.nxdn_voice(3, ran=7, plain_rrc=True), n=1, frames_dir=tmp_path / "nxdn")
    v = result["values"]
    standard, plain = reads[0], reads[1]  # the two receive views of the one rate with a clock, standard first
    assert standard["ber"][0] > 0 and plain["ber"][0] == 0
    assert (v["ber_errors"], v["ber_bits"], v["ber_frames"]) == standard["ber"]
    assert v["ber_est"] == pytest.approx(standard["ber"][0] / standard["ber"][1], abs=1e-5) and v["ber_est"] > 0
    assert (v["plain_rrc_ber_errors"], v["plain_rrc_ber_bits"], v["plain_rrc_ber_est"]) == (0, plain["ber"][1], 0)
    assert v["nxdn_frames"] == len(standard["frames"]) and v["plain_rrc_frames"] == len(plain["frames"])
    assert v["nxdn_sacch_ok"] == v["plain_rrc_sacch_ok"] == 14 and v["plain_rrc_ran"] == v["nxdn_ran"] == 7
    assert (
        v["nxdn_sync_errors"]
        + v["nxdn_lich_filler_errors"]
        + v["nxdn_sacch_errors"]
        + v["nxdn_facch1_first_errors"]
        + v["nxdn_facch1_second_errors"]
        == v["ber_errors"]
    )
    assert analyser.DECODE_NOTE in result["notes"] and analyser.PLAIN_NOTE in result["notes"]
    compared = next(note for note in result["notes"] if note.startswith("Signalling errors: "))
    assert f"({v['ber_errors']} of {v['ber_bits']} bits), 0.00 % through plain RRC" in compared
    # The frames file is cut from the standard filter's decisions too.
    voice = b"".join(b"\x00" + packed for f in standard["frames"] for packed in f["voice"] if packed is not None)
    data = (tmp_path / "nxdn" / "1.frames").read_bytes()
    assert b"".join(data[i : i + 10] for i in range(0, len(data), 10) if data[i] == 0) == voice


def unreadable_call() -> np.ndarray:
    """An NXDN48 call whose pulse the standard receive filter cannot frame and plain RRC can: the reference
    modulator's inverse-sinc transmit shape, the wrong way round for NXDN."""
    return ref.signal("nx48", ref.air("nx48", 7), "inv")


def test_a_key_up_only_plain_rrc_can_frame_is_nxdn_with_nothing_read_through_the_standard_filter(tmp_path):
    folder = tmp_path / "out"
    decoder = setting(fake_decoder(tmp_path), 30)
    path = tmp_path / "iq.u8"
    unreadable_call().tofile(path)
    det = detect(path, ref.FS, ref.IF, threshold_db=10.0)
    audio = keyup_audio.load(det, det.keyups[0], path)
    result = analyser.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    v = result["values"]
    assert v["sync"] is True and v["nxdn_standard_read"] is False and v["nxdn_rate"] == 48
    assert (v["nxdn_frames"], v["nxdn_frames_expected"], v["nxdn_sacch_ok"], v["nxdn_facch1_ok"]) == (0, 0, 0, 0)
    assert v.get("nxdn_frame_share") is None
    # No error estimate, call, RAN or voice is reported: none was read through the standard filter.
    absent = ("ber_est", "ber_errors", "ber_bits", "ber_frames", "nxdn_ran", "nxdn_call", "nxdn_src", "nxdn_dst")
    assert not [key for key in (*absent, "nxdn_voice_frames", "voice_decoded", "voice_file") if key in v]
    assert not folder.exists() or not list(folder.rglob("*.*"))  # no frames file, no audio
    # What plain RRC read is there, under names that say so.
    assert v["plain_rrc_frames"] == v["plain_rrc_frames_expected"] == 18 and v["plain_rrc_sacch_ok"] > 0
    assert v["plain_rrc_ber_bits"] > 0 and v["plain_rrc_ran"] is not None
    assert v["outer_hz"] > 0 and "eye_open" in v  # the headline eye is still the standard filter's
    unread = analyser.UNREAD_NOTE.format(frames=18)
    # The transmitter is called off standard only when the pulse fit says so, not merely because it was unread.
    off = analyser.UNREAD_OFF_STANDARD if v.get("nxdn_shaping") == "plain_rrc" else ""
    assert unread + off in result["notes"] and analyser.DECODE_NOTE not in result["notes"]
    (over,) = result["voice_map"]["transmissions"]
    assert over["reason"] == analyser.UNREAD_REASON and over["frames"] == 0


def test_an_unreadable_key_up_is_listed_as_nxdn_and_exports_no_error_figure(tmp_path):
    run = analyse_to(tmp_path, unreadable_call(), sample_rate=ref.FS, offset_hz=ref.IF)
    row = load(run, "summary.json")["keyups"][0]
    assert row["decode_mode"] == {"mode": "nxdn", "values": {"nxdn_rate": 48, "nxdn_standard_read": False}}
    assert row["eye"]["eye_mode"] == "nxdn" and row["eye"]["nxdn_standard_read"] is False
    assert row["eye"]["ber_est"] is None and row["eye"]["outer_hz"] > 0
    assert not (rev_dir(run) / "nxdn" / "1.frames").exists()
    (exported,) = csv.DictReader(io.StringIO(keyups_csv(build_results(run, 1))))
    assert (
        exported["nxdn_standard_read"] == "false" and exported["nxdn_ber_est"] == "" and exported["nxdn_frames"] == "0"
    )
    assert exported["nxdn_plain_rrc_frames"] == "18" and exported["nxdn_plain_rrc_ber_bits"] != ""


def test_an_older_nxdn_result_exports_its_figures_under_the_filter_they_were_read_through(tmp_path):
    """Setting a verdict rewrites an old run's CSV. A result from before nxdn 2.0.0 read its frames through whichever
    filter looked better: what plain RRC read goes in the plain RRC columns, never the standard ones."""
    run = analyse_to(tmp_path, synthetic.nxdn_voice(3, ran=7, plain_rrc=True))
    results = build_results(run, 1)
    values = results["keyups"][0]["values"]["nxdn"]["values"]
    now = next(csv.DictReader(io.StringIO(keyups_csv(results))))
    assert now["nxdn_standard_read"] == "true" and int(now["nxdn_ber_errors"]) > 0
    assert now["nxdn_plain_rrc_ber_errors"] == "0"

    def stored(view):
        """The same key-up as nxdn 1.4.0 stored it: one set of figures, read through `view`."""
        old = {k: v for k, v in values.items() if k != "nxdn_standard_read" and not k.startswith("plain_rrc_")}
        old.update({k: values[k] for k in ("plain_rrc_eye_open", "plain_rrc_eye_snr_db")})
        if view == "plain_rrc":
            old.update(ber_est=0.0, ber_errors=0, ber_bits=values["plain_rrc_ber_bits"])
        if view:
            old["nxdn_decode_view"] = view
        results["keyups"][0]["values"]["nxdn"]["values"] = old
        return next(csv.DictReader(io.StringIO(keyups_csv(results))))

    standard_cells = ("nxdn_frames", "nxdn_frames_expected", "nxdn_ber_est", "nxdn_ber_errors", "nxdn_ber_bits")
    plain = stored("plain_rrc")
    assert all(plain[cell] == "" for cell in (*standard_cells, "nxdn_standard_read"))
    assert plain["nxdn_plain_rrc_ber_errors"] == "0" and float(plain["nxdn_plain_rrc_ber_est"]) == 0
    assert plain["nxdn_plain_rrc_ber_bits"] == str(values["plain_rrc_ber_bits"])
    assert plain["nxdn_plain_rrc_frames"] == str(values["nxdn_frames"])
    assert plain["nxdn_plain_rrc_sacch_ok"] == str(values["nxdn_sacch_ok"])
    assert plain["nxdn_outer_hz"] == now["nxdn_outer_hz"] and plain["nxdn_rate"] == "48"  # always the standard eye
    # Read through the standard filter: the figures are the standard's and stay where they are.
    spec = stored("spec")
    assert spec["nxdn_ber_errors"] == now["nxdn_ber_errors"] and spec["nxdn_frames"] == now["nxdn_frames"]
    assert spec["nxdn_plain_rrc_ber_errors"] == "" and spec["nxdn_standard_read"] == ""
    # No view recorded: nothing can be called the standard filter's, so those cells are empty.
    unknown = stored(None)
    assert all(unknown[cell] == "" for cell in (*standard_cells, "nxdn_plain_rrc_ber_errors", "nxdn_plain_rrc_frames"))
    assert unknown["nxdn_outer_hz"] == now["nxdn_outer_hz"]


def test_the_card_describes_an_over_the_standard_filter_read_before_one_it_could_not():
    def over(found, compared=None):
        return SimpleNamespace(found=found, sync=SimpleNamespace(shaping={"compared": compared}), core=1)

    voiced = {"frames": [{"voice": [b"x"] * 4, "sacch": {"ok": True}}]}
    signalling = {"frames": [{"voice": [None] * 4, "sacch": {"ok": True}}]}
    unread, read = over(analyser.UNREAD, voiced), over(signalling)
    measured = analyser.NxdnAnalyser(10.0)
    assert measured.primary([unread, read]) is read and measured.primary([unread]) is unread
    # For detection alone the comparison's frames say the unread over is NXDN with voice.
    assert measured.has_voice(unread) and measured.verified_sync(unread) and not measured.has_voice(read)


def test_a_run_writes_nxdn_json_the_whole_result_and_the_frames(tmp_path):
    iq = np.concatenate([synthetic.nxdn_voice(1), synthetic.fm_voice(1.0)])
    folder = analyse_to(tmp_path, iq)
    body = load(folder, "nxdn.json")
    assert list(body["keyups"]) == ["1"] and "no 2400 or 4800 Bd" in body["skipped"]["2"]
    light = body["keyups"]["1"]
    assert light["series"] == [] and light["series_file"] == "nxdn/k01.json" and "density" not in light
    assert load(folder, "nxdn/k01.json")["values"]["nxdn_rate"] == 48
    assert (rev_dir(folder) / "nxdn" / "1.frames").is_file() and (rev_dir(folder) / "nxdn" / "1.json").is_file()


@pytest.mark.parametrize("rate", [48, 96])
@pytest.mark.parametrize("drop", [(0,), (9,), (0, 9), (0, 1, 8, 9)])
def test_complete_modulated_slots_at_unreadable_edges_count_as_lost(tmp_path, rate, drop):
    v = measure(tmp_path, synthetic.nxdn_voice(rate=rate, drop=drop))["values"]
    assert (v["nxdn_frames"], v["nxdn_frames_expected"]) == (10 - len(drop), 10)
    assert v["nxdn_frame_share"] == (10 - len(drop)) / 10
    assert v["nxdn_start_known"] is False  # Only 24 lead-in symbols, even with an intact header.
    assert v["nxdn_end_known"] == (9 not in drop)


def test_nxdn_edge_signalling_survives_sync_damage_but_padding_and_partial_slots_do_not_count():
    frames = nxdn.build_call()
    for i in (0, -1):
        frames[i][1][:10] ^= 3
    padding = np.zeros(500, dtype=int)
    data = np.concatenate([padding, *(d for _, d in frames), padding])
    found = nxdn.inspect(data)
    assert len(found["frames"]) == 8 and found["slots"] == 10
    assert found["start_known"] and found["end_known"]
    cut = nxdn.inspect(data[500 + 192 : -501])
    assert len(cut["frames"]) == cut["slots"] == 8
    assert not cut["start_known"] and not cut["end_known"]


def test_nxdn_csv_reports_lost_frames_and_unconfirmed_edges(tmp_path):
    run = analyse_to(tmp_path, synthetic.nxdn_voice(drop=(0, 9)), only="nxdn")
    summary = load(run, "summary.json")["keyups"][0]["decode_mode"]["values"]
    assert (summary["nxdn_frames"], summary["nxdn_frames_expected"]) == (8, 10)
    assert summary["nxdn_start_known"] is summary["nxdn_end_known"] is False
    row = next(csv.DictReader(io.StringIO(keyups_csv(build_results(run, 1)))))
    assert (row["nxdn_frames"], row["nxdn_frames_expected"], row["nxdn_frame_share"]) == ("8", "10", "0.8")
    assert row["nxdn_start_known"] == row["nxdn_end_known"] == "false"


@pytest.mark.parametrize("rate", [48, 96])
def test_nxdn_unknown_edges_exclude_preamble_tail_and_partial_last_frame(tmp_path, rate):
    frames = synthetic.nxdn_frames(header=False, release=False)
    preamble = np.tile([1, 3], 240)
    tail = np.tile([3, 1], 125)
    partial = frames[-1][1][:72]
    padded = [("lead", preamble), *frames, ("partial", partial), ("tail", tail)]
    v = measure(tmp_path, synthetic.nxdn_voice(rate=rate, frames=padded))["values"]
    assert not v["nxdn_start_known"] and not v["nxdn_end_known"]
    assert v["nxdn_frames"] == v["nxdn_frames_expected"] == 8


# First sync in IQ samples, from correlating the ten sync symbols on each capture's 192-symbol grid.
REAL_STARTS = [
    ("nxdn48-d890-short", 100, 218501, 38, False),
    ("d890-round1-nxdn48", 100, 169987, 46, True),
    ("nxdn96-dm32-short", 50, 151073, 21, False),
    ("d890-round1-nxdn96", 50, 149898, 123, True),
]


def _real_span(folder, iq, spec):
    run = analyse_to(folder, iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"], only="nxdn")
    v = load(run, "nxdn/k01.json")["values"]
    return v["nxdn_frames"], v["nxdn_frames_expected"], v["nxdn_start_known"], v["nxdn_end_known"]


@pytest.mark.parametrize(("name", "sps", "start", "count", "end"), REAL_STARTS)
def test_repeated_headers_and_in_call_vcall_do_not_hide_ruined_start_slots(tmp_path, name, sps, start, count, end):
    iq, spec = load_fixture(name)
    assert _real_span(tmp_path / "clean", iq, spec) == (count, count, True, end)
    for lost in (1, 2, 3, 4, 6) if sps == 50 else (1, 2, 3):
        # Reverse time and conjugate each frame to keep the frequency levels and destroy sync.
        damaged = iq.copy().reshape(-1, 2)
        for i in range(lost):
            at = start + i * 192 * sps
            frame = damaged[at : at + 192 * sps]
            z = frame[:, 0] - 127.5 + 1j * (frame[:, 1] - 127.5)
            # Keep both endpoint phases so the next frame's sync is undisturbed.
            reversed_iq = z[::-1].conj() * np.exp(1j * np.angle(z[0] * z[-1]))
            frame[:] = np.clip(np.rint(np.column_stack((reversed_iq.real, reversed_iq.imag)) + 127.5), 0, 255)
        assert _real_span(tmp_path / str(lost), damaged.ravel(), spec) == (count - lost, count, False, end)


@pytest.mark.parametrize(("name", "sps", "start", "count", "end"), REAL_STARTS)
def test_recording_starts_during_a_call_with_repeated_vcall(tmp_path, name, sps, start, count, end):
    iq, spec = load_fixture(name)
    for skipped in (1, 6, 7) if sps == 100 else (6, 7):
        cut = start + round((skipped - 0.3) * 192 * sps)
        assert _real_span(tmp_path / str(skipped), iq[2 * cut :], spec) == (
            count - skipped,
            count - skipped,
            False,
            end,
        )
