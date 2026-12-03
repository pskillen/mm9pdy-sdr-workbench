"""The `p25` analyser and its codec on synthetic calls built from the spec: the codes, the frames read back, the gate,
the reliability notes and the voice handed to the owner's decoder (a fake one here: nothing names or needs a real
decoder)."""

from __future__ import annotations

import json
import wave

import numpy as np
import pytest
from scipy import signal

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, lab_capture, load, rev_dir
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import p25 as analyser
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.dsp import p25
from workbench.sdk import synthetic

FS = 240_000
RECORD = 19


def measure(tmp_path, iq, index=0, **options):
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    return analyser.run(keyup_audio.load(det, det.keyups[index], path), **options)


def p25_decoder(tmp_path, mode="ok"):
    """A validated `decoders.p25` setting for the fake decoder, reading 19-byte records."""
    return decoders.validate("p25", setting(fake_decoder(tmp_path, mode, record=RECORD), 30))


# --- the codes ------------------------------------------------------------------------------------------------------


def test_the_bch_golay_and_hamming_codes_have_their_distances():
    assert p25._mod2((1 << 63) | 1, p25.BCH_GENERATOR) == 0  # a cyclic code of length 63
    assert p25.BCH_GENERATOR.bit_length() == 48
    assert int(np.bitwise_count(p25.BCH[1:]).min()) == 23
    assert int(p25.GOLAY24[1]) == 0x18EB and int(np.bitwise_count(p25.GOLAY24[1:]).min()) == 8
    assert int(np.bitwise_count(p25.GOLAY18[1:]).min()) == 8 and int(p25.GOLAY18.max()) < 1 << 18
    assert int(np.bitwise_count(p25.HAMMING[1:]).min()) == 3
    assert int(p25.HAMMING[0b100000]) == 0b1000001110  # the first row of the generator matrix


def test_reed_solomon_parity_matches_the_published_generator_matrices():
    # The first rows of the three systematic generator matrices, as a second, independent implementation has them.
    assert p25.rs_parity([1, *[0] * 11], 12) == [0o62, 0o44, 0o03, 0o25, 0o14, 0o16, 0o27, 0o03, 0o53, 0o04, 0o36, 0o47]
    assert p25.rs_parity([0, 1, *[0] * 10], 12) == [
        0o11,
        0o12,
        0o11,
        0o11,
        0o16,
        0o64,
        0o67,
        0o55,
        0o01,
        0o76,
        0o26,
        0o73,
    ]
    assert p25.rs_parity([1, *[0] * 15], 8) == [0o51, 0o45, 0o67, 0o15, 0o64, 0o67, 0o52, 0o12]
    assert p25.rs_parity([1, *[0] * 19], 16)[:7] == [0o74, 0o37, 0o34, 0o06, 0o02, 0o07, 0o44]
    message = list(range(1, 13))
    word = [*message, *p25.rs_parity(message, 12)]
    assert p25.rs_ok(word, 12)
    word[5] ^= 1
    assert not p25.rs_ok(word, 12)


def test_the_trellis_and_its_interleave_round_trip_and_correct_errors():
    assert sorted(p25.TSBK_INTERLEAVE.tolist()) == list(range(98))
    assert p25.TSBK_INTERLEAVE[:6].tolist() == [0, 1, 8, 9, 16, 17]
    assert p25.TSBK_INTERLEAVE[26:30].tolist() == [2, 3, 10, 11]
    bits = np.random.default_rng(2).integers(0, 2, 96, dtype=np.uint8)
    dibits = p25.trellis_encode(bits)
    assert (p25.trellis_decode(dibits)[0] == bits).all() and p25.trellis_decode(dibits)[1] == 0
    dibits[[5, 40]] ^= [1, 2]
    decoded, errors = p25.trellis_decode(dibits)
    assert (decoded == bits).all() and errors == 2
    assert p25.crc_ccitt(np.unpackbits(np.frombuffer(b"123456789", np.uint8))) == 0x31C3 ^ 0xFFFF


# --- frames ---------------------------------------------------------------------------------------------------------


def stream(frames) -> np.ndarray:
    rng = np.random.default_rng(9)
    return np.concatenate([rng.integers(0, 4, 30), *(dibits for _, dibits in frames), rng.integers(0, 4, 30)])


def test_a_call_reads_back_what_was_encoded():
    frames = p25.build_call(2, nac=0x4A7, tgid=4321, src=7001234, kid=0, tsbk_opcodes=(0x3A, 0x02))
    assert [len(d) for _, d in frames] == [396, 864, 864, 864, 864, 216, 180, 180]
    found = p25.inspect(stream(frames))
    assert [f["kind"] for f in found["frames"]] == ["HDU", "LDU1", "LDU2", "LDU1", "LDU2", "TDULC", "TSBK", "TSBK"]
    assert found["nac"] == 0x4A7 and found["nacs_seen"] == 1 and found["ber"][0] == 0
    header, ldu1, ldu2, *_, last, first_block, _ = found["frames"]
    assert header["ok"] and header["tgid"] == 4321 and header["algid"] == 0x80
    assert ldu1["ok"] and ldu1["lc"] == {
        "lco": 0, "mfid": 0, "call": "group", "tgid": 4321, "dst": None, "src": 7001234, "emergency": False
    }  # fmt: skip
    assert ldu2["ok"] and ldu2["algid"] == 0x80 and ldu2["kid"] == 0 and len(ldu2["voice"]) == 9
    assert last["ok"] and last["lc"]["src"] == 7001234
    assert first_block["blocks"] == [{"opcode": 0x3A, "mfid": 0, "ok": True}]


def test_bit_errors_are_corrected_and_counted():
    frames = p25.build_call(1, src=99, tgid=7)
    dibits = stream(frames)
    rng = np.random.default_rng(4)
    hit = rng.choice(len(dibits), 30, replace=False)
    dibits[hit] ^= rng.integers(1, 4, 30)
    found = p25.inspect(dibits)
    assert [f["kind"] for f in found["frames"]] == ["HDU", "LDU1", "LDU2", "TDULC"]
    ldu1 = found["frames"][1]
    assert ldu1["ok"] and ldu1["lc"]["src"] == 99 and ldu1["lc"]["tgid"] == 7
    errors, bits, counted = found["ber"]
    assert errors > 0 and counted == 4 and bits == 4 * 111 + 648 + 240 + 240 + 288


def test_a_sync_without_a_valid_nid_is_not_a_frame():
    rng = np.random.default_rng(6)
    sync = np.array([(p25.SYNC >> (46 - 2 * i)) & 3 for i in range(24)])
    found = p25.inspect(np.concatenate([rng.integers(0, 4, 50), sync, rng.integers(0, 4, 400)]))
    assert found["frames"] == [] and found["nac"] is None


# --- the analyser ---------------------------------------------------------------------------------------------------


def test_a_clean_group_call(tmp_path):
    result = measure(tmp_path, synthetic.p25_voice(2, offset_hz=300), n=1, frames_dir=tmp_path / "p25")
    v = result["values"]
    assert v["symbol_rate_hz"] == pytest.approx(4800, abs=0.2) and v["carrier_offset_hz"] == pytest.approx(300, abs=80)
    assert v["outer_hz"] == pytest.approx(1800, rel=0.02) and v["inner_hz"] == pytest.approx(600, rel=0.03)
    assert v["eye_open"] > 0.8 and v["eye_open"] > v["eye_open_raw"] and v["decisions_reliable"]
    assert abs(v["outer_vs_nominal_pct"]) < 2
    assert v["p25_nac"] == 0x293 and v["p25_frames"] == v["p25_frames_expected"] == 6
    assert v["p25_duid_counts"] == {"HDU": 1, "LDU1": 2, "LDU2": 2, "TDULC": 1}
    assert (v["p25_call"], v["p25_tgid"], v["p25_src"], v["p25_dst"], v["p25_lc_ok"]) == (
        "group",
        1001,
        1234567,
        None,
        True,
    )
    assert v["p25_encrypted"] is False and v["p25_algid"] == 0x80
    assert v["ber_est"] == 0 and v["ber_frames"] == 6
    assert v["p25_imbe_frames"] == 36 and "voice_decoded" not in v  # no decoder set: the voice stays undecoded
    assert [d["name"] for d in result["density"]] == ["raw", "c4fm"] and len(result["table"]["rows"]) == 2
    described = json.loads((tmp_path / "p25" / "1.json").read_text())
    assert described["format"] == "p25-imbe144-v1" and described["frames"] == 36 and described["erasures"] == 0
    assert (tmp_path / "p25" / "1.frames").stat().st_size == 36 * RECORD


def test_confirmed_frames_without_link_control_still_pass_detect_and_expect(tmp_path):
    headers = [synthetic.p25_frames(1, seed=seed, tgid=1001 + seed)[0] for seed in range(1, 9)]
    iq = synthetic.p25_voice(frames=headers)
    measured = measure(tmp_path, iq)
    expected = measure(tmp_path, iq, expect=True, n=1, frames_dir=tmp_path / "p25")
    assert measured == expected
    assert expected["values"]["p25_frames"] == 8
    assert "p25_src" not in expected["values"] and "p25_lc_ok" not in expected["values"]
    assert not (tmp_path / "p25").exists()


def test_p25_expect_can_find_frames_past_a_rejected_clock(tmp_path):
    header = synthetic.p25_frames(1)[0]
    iq = synthetic.p25_voice(frames=[header] * 5)
    skipped = measure(tmp_path, iq)
    assert isinstance(skipped, Skipped) and "no 4800 Bd symbol clock" in skipped.reason
    result = measure(tmp_path, iq, expect=True)
    assert result["status"] == "ok" and result["values"]["p25_frames"] == 5
    assert "symbol_rate_hz" not in result["values"]
    assert any("clock check" in note for note in result["notes"])


def test_expect_keeps_confirmed_sync_if_the_raw_eye_fails(tmp_path, monkeypatch):
    def short_eye(*args, **kwargs):
        raise ValueError("too short for an eye")

    monkeypatch.setattr(analyser.P25Analyser, "fit_synced_views", short_eye)
    result = measure(tmp_path, synthetic.p25_voice(1), expect=True)
    assert result["status"] == "ok" and result["values"]["sync"] is True
    assert result["values"]["p25_frames"] == 4 and result["values"]["eye_snr_db"] > 6
    assert {"p25_src", "voice_decoded"}.isdisjoint(result["values"])
    assert "The raw eye could not be fitted." in result["notes"]


def test_the_frames_file_holds_the_voice_bits_that_were_sent(tmp_path):
    frames = synthetic.p25_frames(1, seed=5)
    measure(tmp_path, synthetic.p25_voice(frames=frames), n=1, frames_dir=tmp_path / "p25")
    data = (tmp_path / "p25" / "1.frames").read_bytes()
    sent = p25._data_bits(frames[1][1])[112:]  # the LDU1
    for k, at in enumerate(p25.LDU_VOICE):
        record = data[RECORD * k : RECORD * (k + 1)]
        assert record[0] == 0 and record[1:] == np.packbits(sent[at : at + 144]).tobytes()


def test_a_private_encrypted_call_with_a_trunking_block_is_not_handed_to_the_decoder(tmp_path):
    iq = synthetic.p25_voice(1, dst=7654321, algid=0x84, kid=5, terminator="TDU", tsbk_opcodes=(0x3A,))
    folder = tmp_path / "p25"
    result = measure(tmp_path, iq, n=1, frames_dir=folder, voice_dir=folder, decoder=p25_decoder(tmp_path))
    v = result["values"]
    assert (v["p25_call"], v["p25_dst"], v["p25_tgid"], v["p25_src"]) == ("private", 7654321, None, 1234567)
    assert v["p25_encrypted"] is True and v["p25_algid"] == 0x84 and v["p25_kid"] == 5
    assert v["p25_duid_counts"] == {"HDU": 1, "LDU1": 1, "LDU2": 1, "TDU": 1, "TSBK": 1}
    assert v["p25_tsbk_opcodes"] == [0x3A]
    assert v["voice_decoded"] is False and "encrypted" in v["voice_reason"]
    assert any("0x84" in note for note in result["notes"])
    assert (folder / "1.frames").is_file() and not (folder / "k01-voice.wav").exists()


def test_a_call_whose_encryption_was_not_read_is_still_handed_to_the_decoder(tmp_path):
    # An encrypted call with no header and its LDU2 lost: nothing says it is encrypted, so (amateur P25 being clear)
    # the call is decoded. Only a call read as encrypted is held back.
    iq = synthetic.p25_voice(1, algid=0x84, kid=5, header=False, drop=(1,))
    folder = tmp_path / "p25"
    result = measure(tmp_path, iq, n=1, frames_dir=folder, voice_dir=folder, decoder=p25_decoder(tmp_path))
    v = result["values"]
    assert v["p25_duid_counts"].get("HDU", 0) == 0 and v["p25_duid_counts"].get("LDU2", 0) == 0
    assert "p25_encrypted" not in v
    assert v["voice_decoded"] is True and (folder / "k01-voice.wav").is_file()


def test_low_deviation_and_a_lost_frame_show_in_the_values(tmp_path):
    result = measure(tmp_path, synthetic.p25_voice(3, outer_hz=1500, drop=(3,)), n=1, frames_dir=tmp_path / "p25")
    v = result["values"]
    assert v["outer_vs_nominal_pct"] == pytest.approx(-16.7, abs=1.5) and v["ratio"] == pytest.approx(1 / 3, abs=0.01)
    assert v["p25_frames"] == 7 and v["p25_frames_expected"] == 8 and v["p25_frame_share"] == 0.875
    assert v["p25_imbe_frames"] == 54
    assert json.loads((tmp_path / "p25" / "1.json").read_text())["erasures"] == 9


def closed_eye_call() -> np.ndarray:
    """A P25 call from a transmitter whose modulator blocks DC (a 140 Hz high-pass after the C4FM pulse): the frame
    syncs are still found, but the levels wander and the eye closes. Plain noise cannot do this here: the gate's
    4800 Bd clock line drowns (under 18 dB SNR) before the eye closes."""
    frames = synthetic.p25_frames(3, seed=8)
    rng = np.random.default_rng(3)
    dibits = np.concatenate([rng.integers(0, 4, 24), *(d for _, d in frames), rng.integers(0, 4, 24)])
    high_pass = signal.firwin(4001, 140, fs=192_000, pass_zero=False)
    taps = signal.fftconvolve(p25.tx_taps(40), high_pass, "full")
    return synthetic._symbols_iq(p25.DIBIT_SYMBOL[dibits], taps, 1800.0, seed=8)


def test_a_closed_eye_says_its_decisions_are_not_trusted(tmp_path):
    result = measure(tmp_path, closed_eye_call())
    v = result["values"]
    assert v["decisions_reliable"] is False and "too closed" in v["decisions_reason"]
    assert "outer_vs_nominal_pct" not in v and v["decisions_reason"] in result["notes"]
    assert 0 < v["p25_frames"] < v["p25_frames_expected"] and v["ber_est"] > 0.005
    assert any("the true rate is higher" in note for note in result["notes"])


def test_a_noisy_call_still_reads_and_says_what_its_ber_covers(tmp_path):
    v = measure(tmp_path, synthetic.p25_voice(3, snr_db=20, seed=8))["values"]
    assert v["decisions_reliable"] is True and v["p25_frames"] == v["p25_frames_expected"] == 8
    assert v["p25_src"] == 1234567 and v["p25_lc_ok"] is True


@pytest.mark.parametrize(
    ("scene", "reason"),
    [
        ("fm", "no 4800 Bd symbol clock"),
        ("m17", "no P25 frame sync"),
        ("fsk4", "no P25 frame sync"),
        ("dmr", "4800 Bd"),
        ("dead", "no 4800 Bd symbol clock"),
        ("noise", "4800 Bd"),
    ],
)
def test_the_gate_turns_other_modes_away(tmp_path, scene, reason):
    rng = np.random.default_rng(5)
    quiet, loud = rng.normal(0, 1, (2, FS // 2)), rng.normal(0, 30, (2, FS))
    iq = {
        "fm": lambda: synthetic.fm_voice(1.0),
        "m17": lambda: lab_capture("ideal"),
        "fsk4": lambda: synthetic.fsk4_burst(1.0, 0.5),
        "dmr": lambda: synthetic.dmr_voice(3),
        "dead": lambda: synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4),
        "noise": lambda: synthetic.to_u8(
            np.concatenate([quiet[0] + 1j * quiet[1], loud[0] + 1j * loud[1], quiet[0] + 1j * quiet[1]])
        ),
    }[scene]()
    result = measure(tmp_path, iq)
    assert isinstance(result, Skipped) and reason in result.reason, result


# --- voice ----------------------------------------------------------------------------------------------------------


def test_voice_is_handed_to_the_decoder_and_written(tmp_path):
    folder = tmp_path / "p25"
    iq = synthetic.p25_voice(3, drop=(3,))
    result = measure(tmp_path, iq, n=1, frames_dir=folder, voice_dir=folder, decoder=p25_decoder(tmp_path))
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_reason"] is None and v["voice_codec"] == 7200
    assert v["voice_frames"] == 45 and v["voice_frames_missing"] == 9 and v["voice_s"] == pytest.approx(54 * 0.02)
    assert v["voice_file"] == "p25/k01-voice.wav" and not v["voice_silent"]
    assert v["voice_decoder"] == "fake-dmr-ok" and len(v["voice_decoder_sha256"]) == 64
    assert "c2_energy_median" not in v and "voice_frames_skipped" not in v
    with wave.open(str(folder / "k01-voice.wav")) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getnframes()) == (8000, 1, 54 * 160)
        pcm = np.frombuffer(wav.readframes(54 * 160), "<i2")
    assert not pcm[18 * 160 : 27 * 160].any()  # the lost second LDU1 is silence
    assert pcm[: 18 * 160].any() and pcm[27 * 160 :].any()
    assert any("9 of 54 voice frames were missing" in note for note in result["notes"])


def test_a_failing_decoder_costs_the_key_up_only_its_voice(tmp_path):
    folder = tmp_path / "p25"
    iq = synthetic.p25_voice(1)
    result = measure(tmp_path, iq, n=1, frames_dir=folder, voice_dir=folder, decoder=p25_decoder(tmp_path, "exit"))
    v = result["values"]
    assert v["voice_decoded"] is False and "exited with code 3" in v["voice_reason"] and "P25" in v["voice_reason"]
    assert v["p25_frames"] == 4 and v["p25_imbe_frames"] == 18
    assert any("decoder says: no good" in note for note in result["notes"])


# --- a run ----------------------------------------------------------------------------------------------------------


def test_a_run_writes_p25_json_the_whole_result_and_the_frames(tmp_path):
    iq = np.concatenate([synthetic.p25_voice(1), synthetic.fm_voice(1.0)])
    folder = analyse_to(tmp_path, iq)
    body = load(folder, "p25.json")
    assert list(body["keyups"]) == ["1"] and "no 4800 Bd symbol clock" in body["skipped"]["2"]
    light = body["keyups"]["1"]
    assert light["series"] == [] and light["series_file"] == "p25/k01.json" and "density" not in light
    whole = load(folder, "p25/k01.json")
    assert whole["density"] and whole["values"]["p25_nac"] == 0x293 and light["units"]["outer_hz"] == "Hz"
    assert (rev_dir(folder) / "p25" / "1.frames").is_file() and (rev_dir(folder) / "p25" / "1.json").is_file()
    assert "1" in load(folder, "fsk4.json")["keyups"]  # a P25 key-up also gets its generic 4FSK eye


def test_a_run_hands_p25_voice_to_its_own_decoder_and_dmr_keeps_its_own(tmp_path):
    p25_setting = p25_decoder(tmp_path)
    folder = analyse_to(tmp_path, synthetic.p25_voice(1), voice_decoders={"p25": p25_setting})
    v = load(folder, "p25/k01.json")["values"]
    assert v["voice_decoded"] is True and v["voice_file"] == "p25/k01-voice.wav"
    assert (rev_dir(folder) / "p25" / "k01-voice.wav").is_file()
    # the DMR decoder alone never touches a P25 key-up
    other = analyse_to(tmp_path, synthetic.p25_voice(1), name="dmr-only", voice_decoders={"dmr": p25_setting})
    assert "voice_decoded" not in load(other, "p25/k01.json")["values"]


def test_the_worker_reads_every_modes_decoder_from_the_command_line(tmp_path):
    from tests.fsk4_helpers import build_run
    from workbench.analysis import worker

    folder = build_run(tmp_path, synthetic.p25_voice(1))
    given = json.dumps({"p25": p25_decoder(tmp_path), "nxdn": "not a setting"})
    assert worker.main([str(folder), "--rev", "1", "--decoders", given]) == 0
    assert load(folder, "p25/k01.json")["values"]["voice_decoded"] is True
    other = build_run(tmp_path, synthetic.p25_voice(1), name="bad")
    assert worker.main([str(other), "--rev", "1", "--decoders", "not json"]) == 0  # ignored, never fatal
    assert "voice_decoded" not in load(other, "p25/k01.json")["values"]


def test_long_keyup_uses_the_project_limit_in_full_and_targeted_analysis(tmp_path):
    from workbench.analysis.worker import analyse_keyup

    frames = synthetic.p25_frames(55)
    iq = synthetic.p25_voice(frames=frames)
    decoder = p25_decoder(tmp_path)
    default = measure(tmp_path, iq, n=1, frames_dir=tmp_path / "default", decoder=decoder)
    assert default["values"]["analysed_s"] == 10
    assert "The decoded voice covers the first 10 s of the key-up." in default["notes"]

    capped = measure(tmp_path, iq, max_analysed_s=12.5, n=1, frames_dir=tmp_path / "capped", decoder=decoder)
    assert capped["values"]["analysed_s"] == 12.5
    assert capped["values"]["p25_frames"] > default["values"]["p25_frames"]
    assert "Only the first 12.5 s of the key-up was analysed." in capped["notes"]
    assert "The decoded voice covers the first 12.5 s of the key-up." in capped["notes"]

    voice_decoders = {"p25": decoder}
    folder = analyse_to(
        tmp_path,
        iq,
        only="p25",
        manifest={"analysers": {"p25": {"options": {"max_analysed_s": 30}}}},
        voice_decoders=voice_decoders,
    )
    analyse_keyup(folder, 2, base_rev=1, number=1, analyser="p25", voice_decoders=voice_decoders)
    for revision in (1, 2):
        result = load(folder, "p25/k01.json", revision)
        readings = result["values"]
        assert readings["analysed_s"] == pytest.approx(20, abs=0.2)
        assert readings["p25_frames"] == len(frames)
        assert readings["voice_frames"] == 55 * 2 * 9
        assert all(not note.startswith("The decoded voice covers the first") for note in result["notes"])
