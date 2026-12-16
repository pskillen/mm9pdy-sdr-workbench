"""The `nxdn` analyser and its decoder on synthetic calls built from the spec: the codes, the frames read back, both
rates, the gate, the reliability note, the frames file and the owner's decoder (a fake one)."""

from __future__ import annotations

import gzip
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, lab_capture, load, rev_dir
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import nxdn as analyser
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.dsp import nxdn
from workbench.sdk import synthetic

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
    assert any("the true rate is higher" in note for note in result["notes"])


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


def test_a_run_writes_nxdn_json_the_whole_result_and_the_frames(tmp_path):
    iq = np.concatenate([synthetic.nxdn_voice(1), synthetic.fm_voice(1.0)])
    folder = analyse_to(tmp_path, iq)
    body = load(folder, "nxdn.json")
    assert list(body["keyups"]) == ["1"] and "no 2400 or 4800 Bd" in body["skipped"]["2"]
    light = body["keyups"]["1"]
    assert light["series"] == [] and light["series_file"] == "nxdn/k01.json" and "density" not in light
    assert load(folder, "nxdn/k01.json")["values"]["nxdn_rate"] == 48
    assert (rev_dir(folder) / "nxdn" / "1.frames").is_file() and (rev_dir(folder) / "nxdn" / "1.json").is_file()
