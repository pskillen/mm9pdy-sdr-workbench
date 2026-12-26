"""The `dpmr` analyser: synthetic calls from an independent encoder written from the spec (tests/reference_dpmr.py),
both receive filters, the gate against every other mode (and the other modes against dPMR), the frames file, the
owner's decoder (a fake one) and short cuts of two real radios."""

from __future__ import annotations

import csv
import gzip
import io
import json
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from tests import reference_dpmr as ref
from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, lab_capture, load, rev_dir
from workbench import decoders
from workbench.analysis import keyup_audio
from workbench.analysis.builtins import dmr, m17, nxdn, p25
from workbench.analysis.builtins import dpmr as analyser
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.dsp import nxdn as dsp_nxdn
from workbench.profiles import resolve_profile
from workbench.sdk import synthetic
from workbench.store.export import build_results, keyups_csv

FS = 240_000
IQ = Path(__file__).parent / "fixtures" / "iq"


def load_keyup(tmp_path, iq, index=0, *, offset_hz=50_000.0):
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, FS, offset_hz, threshold_db=10.0)
    return keyup_audio.load(det, det.keyups[index], path)


def measure(tmp_path, iq, index=0, *, module=analyser, offset_hz=50_000.0, **options):
    """`module` on the `index`th key-up detected in `iq`; `options` go to `run` (`n` is the key-up number)."""
    return module.run(load_keyup(tmp_path, iq, index, offset_hz=offset_hz), **options)


def reference_call(superframes=3, *, seed=4, **options):
    """A call from the independent encoder as IQ, and its vocoder bits frame by frame."""
    parts, voice = ref.call(np.random.default_rng(seed), superframes, **options)
    return parts, voice


def load_fixture(name):
    spec = json.loads((IQ / f"{name}.json").read_text())
    return np.frombuffer(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()), np.uint8), spec


# --- synthetic calls ------------------------------------------------------------------------------------------------


def test_a_clean_call_from_the_independent_encoder(tmp_path):
    parts, voice = reference_call(3, called=ref.b2("1234567"), own=ref.b2("012345*"), code="F75757")
    result = measure(tmp_path, synthetic.dpmr_voice(frames=parts, offset_hz=200), n=1, frames_dir=tmp_path / "dpmr")
    v = result["values"]
    assert v["symbol_rate_hz"] == pytest.approx(2400, abs=1) and v["carrier_offset_hz"] == pytest.approx(200, abs=80)
    assert v["nominal_outer_hz"] == 1050 and v["outer_hz"] == pytest.approx(1050, rel=0.03)
    assert v["ratio"] == pytest.approx(1 / 3, abs=0.02) and v["eye_open"] > 0.6 and v["decisions_reliable"]
    assert v["dpmr_frames"] == v["dpmr_frames_expected"] == v["dpmr_cch_ok"] == 12 and v["dpmr_cch_failed"] == 0
    assert (v["dpmr_header_ok"], v["dpmr_end_ok"], v["dpmr_header_type"]) == (2, 2, "communication start")
    assert (v["dpmr_colour_code"], v["dpmr_colour_number"], v["dpmr_colour_group"]) == ("F75757", 48, "B")
    assert (v["dpmr_called_id"], v["dpmr_called"]) == ("0x1B91FD", "1234567")
    assert (v["dpmr_own_id"], v["dpmr_own"], v["dpmr_addressing"]) == ("0x02C00A", "012345*", "dialled")
    assert (v["dpmr_mode"], v["dpmr_format"], v["dpmr_version"], v["dpmr_ids_from"]) == (
        "voice",
        "peer-to-peer",
        0,
        "header",
    )
    assert v["ber_est"] == 0 and v["ber_errors"] == 0 and v["ber_bits"] == 1560
    assert (v["dpmr_shaping"], v["dpmr_standard_read"]) == ("spec", True) and "dpmr_decode_view" not in v
    assert (v["plain_rrc_frames"], v["plain_rrc_cch_ok"], v["plain_rrc_colour_code"]) == (12, 12, "F75757")
    assert [d["name"] for d in result["density"]] == ["raw", "dpmr"]
    assert v["dpmr_voice_frames"] == 48 and "voice_decoded" not in v
    described = json.loads((tmp_path / "dpmr" / "1.json").read_text())
    assert (described["format"], described["frames"], described["erasures"], described["frame_ms"]) == (
        "dpmr-ambe72-v1",
        48,
        0,
        20,
    )
    data = (tmp_path / "dpmr" / "1.frames").read_bytes()
    sent = b"".join(b"\x00" + np.packbits(tch[72 * k : 72 * k + 72]).tobytes() for tch in voice for k in range(4))
    assert data == sent  # the vocoder bits exactly as the independent encoder put them on air


def test_initial_services_ids_read_as_a_common_id_with_the_raw_value(tmp_path):
    v = measure(tmp_path, synthetic.dpmr_voice(frames=reference_call(2)[0]))["values"]
    assert (v["dpmr_colour_code"], v["dpmr_colour_group"], v["dpmr_addressing"]) == ("577577", "A", "isf")
    assert (v["dpmr_called"], v["dpmr_called_id"]) == ("Common ID 1", "0x01FFFF")
    assert (v["dpmr_own"], v["dpmr_own_id"]) == ("Common ID 1", "0x01FFFF")


def test_a_plain_rrc_transmitter_reports_the_standard_filters_errors_not_the_plain_ones(tmp_path):
    """A bench tool reports what a standard receiver reads. A plain RRC transmitter with some noise decodes cleanly
    through plain RRC and with errors through the standard filter: the errors are the reading, the clean decode a
    labelled comparison."""
    parts, _ = reference_call(6)
    iq = synthetic.dpmr_voice(frames=parts, plain_rrc=True, snr_db=24)
    result = measure(tmp_path, iq, n=1, frames_dir=tmp_path / "dpmr")
    v = result["values"]
    assert v["dpmr_shaping"] == "plain_rrc" and v["dpmr_standard_read"] is True and "dpmr_decode_view" not in v
    assert v["plain_rrc_ber_errors"] == 0 and v["plain_rrc_frames"] == v["plain_rrc_cch_ok"] == 24
    assert v["ber_errors"] > 0 and v["ber_est"] > 0  # the standard filter's errors, not the plain filter's zero
    assert v["ber_errors"] == sum(v[f"dpmr_{part}_errors"] for part in analyser.BER_PARTS)
    assert v["dpmr_frames"] <= v["plain_rrc_frames"] and v["dpmr_cch_ok"] <= v["dpmr_frames"]
    assert v["plain_rrc_outer_hz"] == pytest.approx(1050, rel=0.03)
    assert (
        v["outer_vs_nominal_pct"] > 5 and v["eye_open"] < v["plain_rrc_eye_open"]
    )  # the headline is the standard view
    assert analyser.PLAIN_NOTE in result["notes"] and analyser.DECODE_NOTE in result["notes"]
    compared = next(note for note in result["notes"] if note.startswith("Signalling errors:"))
    assert f"({v['ber_errors']} of {v['ber_bits']} bits)" in compared and "0.00 % through plain RRC (0 of" in compared
    described = json.loads((tmp_path / "dpmr" / "1.json").read_text())
    assert described["frames"] == v["dpmr_voice_frames"] == 4 * v["dpmr_frames_expected"]


def over_boosted_iq(parts, *, power=1.5, snr_db=30.0, seed=3):
    """A call sent with a pulse no standard radio sends: a root-raised cosine times (x/sin x)^power, the reverse of
    the standard's sin(x)/x. The standard receive filter boosts the same band again and its eye shuts; a plain
    root-raised cosine still reads it."""
    sps = synthetic.SPS * 4800 // analyser.BAUD

    def response(f):
        x = np.pi * np.where((f > 0) & (f < 1), f, 0.5)
        boost = np.where(f > 0, (x / np.sin(x)) ** power, 1.0)
        return dsp_nxdn._rrc_response(f, 0.2) * np.where(f <= 0.6, boost, 0.0)

    pulse = dsp_nxdn._pulse(sps, response, 8)
    pulse = pulse / signal.fftconvolve(pulse, dsp_nxdn.rx_taps(sps, plain=True)).max()
    rng = np.random.default_rng(seed)
    dibits = np.concatenate([rng.integers(0, 4, 24), *(d for _, d in parts), rng.integers(0, 4, 24)])
    return synthetic._symbols_iq(
        dsp_nxdn.DIBIT_SYMBOL[dibits],
        pulse,
        1050.0,
        sps=sps,
        pad=0.5,
        offset_hz=0.0,
        snr_db=snr_db,
        fs=FS,
        rf_hz=50_000.0,
        seed=seed,
    )


@pytest.mark.parametrize("snr_db", (12.0, 30.0))
def test_dpmr_that_only_plain_rrc_can_read_is_named_and_nothing_is_reported_from_it(tmp_path, snr_db):
    """When the standard filter finds no frame and plain RRC does, the key-up is still dPMR, said plainly: zero
    standard counts, no error estimate, no IDs, no frames file and no decoder run. An over-boosted transmit pulse
    does this at any signal level."""
    ran = tmp_path / "ran"
    script = tmp_path / "tell-tale"
    script.write_text(f"#!/bin/sh\ntouch {ran}\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    result = measure(
        tmp_path,
        over_boosted_iq(reference_call(3)[0], snr_db=snr_db),
        n=1,
        frames_dir=tmp_path / "dpmr",
        voice_dir=tmp_path / "dpmr",
        decoder=decoders.validate("dpmr", setting(script, 30)),
    )
    v = result["values"]
    assert v["sync"] is True and v["dpmr_standard_read"] is False
    assert (v["dpmr_frames"], v["dpmr_frames_expected"], v["dpmr_cch_ok"], v["dpmr_header_ok"], v["dpmr_end_ok"]) == (
        0,
        0,
        0,
        0,
        0,
    )
    assert not {"ber_est", "ber_errors", "ber_bits", "dpmr_called", "dpmr_own", "dpmr_colour_code", "dpmr_mode"} & set(
        v
    )
    assert "dpmr_voice_frames" not in v and "voice_decoded" not in v
    assert (v["plain_rrc_frames"], v["plain_rrc_colour_code"]) == (12, "577577") and v["plain_rrc_ber_errors"] > 0
    assert v["plain_rrc_called_id"] == v["plain_rrc_own_id"] == "0x01FFFF"
    assert any("could not be read through the standard receive filter" in note for note in result["notes"])
    assert not ran.exists() and not (tmp_path / "dpmr" / "1.frames").exists()
    assert result["voice_map"]["transmissions"][0]["reason"] == analyser.UNREAD_REASON


def test_the_receive_filter_recovers_a_weak_clock(tmp_path):
    parts, _ = reference_call(5)
    v = measure(tmp_path, synthetic.dpmr_voice(frames=parts, snr_db=18))["values"]
    assert v["symbol_line"] < 10  # the generic gate's test fails on the raw discriminator
    assert v["dpmr_frames"] == v["dpmr_frames_expected"] == v["dpmr_cch_ok"] == 20


def test_a_missed_header_takes_the_ids_from_the_control_channel(tmp_path):
    parts, _ = reference_call(2, called=0x05FFFF, own=0x07FFFF)
    result = measure(tmp_path, synthetic.dpmr_voice(frames=parts, drop=(0,)))
    v = result["values"]
    assert v["dpmr_header_ok"] == 0 and v["dpmr_ids_from"] == "cch" and "dpmr_header_type" not in v
    assert (v["dpmr_called"], v["dpmr_own"]) == ("Common ID 5", "Common ID 7") and v["dpmr_frames"] == 8
    assert any("No header passed its CRC" in note for note in result["notes"])


def test_an_id_whose_crc_failed_is_not_shown(tmp_path):
    parts, _ = reference_call(2, called=0x05FFFF, own=0x07FFFF)
    for index in (1, 5):  # the two frames that carry the called ID's top half: break a whole control channel symbol run
        broken = parts[index][1].copy()
        broken[12:16] ^= 3
        parts[index] = ("V", broken)
    v = measure(tmp_path, synthetic.dpmr_voice(frames=parts, drop=(0,)))["values"]
    assert (v["dpmr_cch_ok"], v["dpmr_cch_failed"], v["dpmr_cch_excluded"]) == (6, 2, 2)
    assert "dpmr_called" not in v and "dpmr_called_id" not in v and "dpmr_addressing" in v
    assert (v["dpmr_own"], v["dpmr_own_id"]) == ("Common ID 7", "0x07FFFF")


def test_a_lost_frame_is_erasures_in_the_frames_file(tmp_path):
    parts, voice = reference_call(2)
    result = measure(
        tmp_path, synthetic.dpmr_voice(frames=parts, drop=(3,)), n=1, frames_dir=tmp_path / "dpmr"
    )  # part 3 is the third payload frame
    v = result["values"]
    assert (v["dpmr_frames"], v["dpmr_frames_expected"], v["dpmr_voice_frames"]) == (7, 8, 32)
    data = (tmp_path / "dpmr" / "1.frames").read_bytes()
    records = [data[i : i + 10] for i in range(0, len(data), 10)]
    assert all(r == b"\x01" + bytes(9) for r in records[8:12])
    assert records[12][1:] == np.packbits(voice[3][:72]).tobytes() and records[12][0] == 0
    assert json.loads((tmp_path / "dpmr" / "1.json").read_text())["erasures"] == 4


def test_frames_lost_at_the_start_of_a_call_show_as_lost_everywhere(tmp_path):
    """Header and end frame read, the first half of the call lost: a poor signal must look poor. The frames are
    expected, the share is a half and the frames file holds them as erasures."""
    parts, voice = reference_call(10)  # H, 40 payload frames, E
    result = measure(
        tmp_path, synthetic.dpmr_voice(frames=parts, drop=tuple(range(1, 21))), n=1, frames_dir=tmp_path / "dpmr"
    )
    v = result["values"]
    assert (v["dpmr_header_ok"], v["dpmr_end_ok"], v["dpmr_start_known"], v["dpmr_end_known"]) == (2, 2, True, True)
    assert (v["dpmr_frames"], v["dpmr_frames_expected"], v["dpmr_frame_share"]) == (20, 40, 0.5)
    assert "20 of 40 expected frames were not found." in result["notes"]
    assert any(note.startswith("BER covers 20 of 40 frames") for note in result["notes"])
    data = (tmp_path / "dpmr" / "1.frames").read_bytes()
    records = [data[i : i + 10] for i in range(0, len(data), 10)]
    assert len(records) == v["dpmr_voice_frames"] == 160 and all(r == b"\x01" + bytes(9) for r in records[:80])
    assert records[80] == b"\x00" + np.packbits(voice[20][:72]).tobytes()
    described = json.loads((tmp_path / "dpmr" / "1.json").read_text())
    assert (described["frames"], described["erasures"]) == (160, 80)
    assert result["voice_map"]["transmissions"][0]["frames_missing"] == 80


def test_frames_lost_at_the_end_of_a_call_show_as_lost(tmp_path):
    parts, _ = reference_call(10)
    result = measure(
        tmp_path, synthetic.dpmr_voice(frames=parts, drop=tuple(range(21, 41))), n=1, frames_dir=tmp_path / "dpmr"
    )
    v = result["values"]
    assert (v["dpmr_frames"], v["dpmr_frames_expected"], v["dpmr_frame_share"], v["dpmr_end_ok"]) == (20, 40, 0.5, 2)
    described = json.loads((tmp_path / "dpmr" / "1.json").read_text())
    assert (described["frames"], described["erasures"]) == (160, 80)


def test_without_the_header_or_the_end_frame_the_result_says_that_edge_is_unknown(tmp_path):
    """No header: frames may have been lost before the first one found, and nothing can count them. The result says
    so and never reads as a whole call."""
    parts, _ = reference_call(10)
    late = measure(tmp_path, synthetic.dpmr_voice(frames=parts, drop=tuple(range(9))))
    v = late["values"]
    assert (v["dpmr_start_known"], v["dpmr_end_known"], v["dpmr_frames"], v["dpmr_frames_expected"]) == (
        False,
        True,
        32,
        32,
    )
    assert any("header was not read" in n and "before the first frame found" in n for n in late["notes"])
    cut = measure(tmp_path, synthetic.dpmr_voice(frames=parts, drop=(0, *range(1, 5), *range(37, 42))))
    v = cut["values"]
    assert (v["dpmr_start_known"], v["dpmr_end_known"], v["dpmr_frames"], v["dpmr_frames_expected"]) == (
        False,
        False,
        32,
        32,
    )
    assert any("header and the end frame were not read" in n and "is a minimum" in n for n in cut["notes"])
    whole = measure(tmp_path, synthetic.dpmr_voice(frames=parts))
    assert whole["values"]["dpmr_start_known"] is whole["values"]["dpmr_end_known"] is True
    assert not any("not read" in n or "were not found" in n for n in whole["notes"])


def test_a_clean_call_on_a_colour_code_near_the_end_sync_is_read_whole(tmp_path):
    """Channel code 7D5FF5 is one bit from FS3, and with these IDs a control channel passes an end block's CRC: the
    call must not stop at its third frame."""
    parts, _ = reference_call(10, called=ref.b2("1234567"), own=ref.b2("1000022"), code="7D5FF5")
    result = measure(tmp_path, synthetic.dpmr_voice(frames=parts), n=1, frames_dir=tmp_path / "dpmr")
    v = result["values"]
    assert (v["dpmr_frames"], v["dpmr_frames_expected"], v["dpmr_frame_share"]) == (40, 40, 1.0)
    assert (v["dpmr_end_ok"], v["dpmr_voice_frames"], v["ber_errors"], v["dpmr_colour_code"]) == (2, 160, 0, "7D5FF5")
    assert (v["dpmr_called"], v["dpmr_own"]) == ("1234567", "1000022")


def test_the_ber_is_called_a_lower_bound_when_a_block_failed_its_crc(tmp_path):
    parts, _ = reference_call(3)
    broken = parts[2][1].copy()
    broken[12:16] ^= 3  # a run of wrong symbols in one control channel: Hamming cannot hide it and the CRC fails
    parts[2] = ("V", broken)
    result = measure(tmp_path, synthetic.dpmr_voice(frames=parts))
    assert result["values"]["dpmr_cch_failed"] == 1
    assert any(n.startswith("BER is a lower bound: 1 block failed the CRC") for n in result["notes"])
    clean = measure(tmp_path, synthetic.dpmr_voice(frames=reference_call(3)[0]))
    assert not any("lower bound" in n for n in clean["notes"])


def test_low_deviation_shows_against_the_nominal(tmp_path):
    v = measure(tmp_path, synthetic.dpmr_voice(frames=reference_call(2)[0], outer_hz=900))["values"]
    assert v["outer_vs_nominal_pct"] == pytest.approx(-14.3, abs=2) and v["dpmr_frames"] == v["dpmr_frames_expected"]


# --- the gate, both ways --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("scene", "reason"),
    [
        ("fm", analyser.NO_CLOCK),
        ("nxdn48", analyser.NO_SYNC),  # the same clock and the same 192-symbol frame, but no dPMR sync or CRC
        ("nxdn96", analyser.NO_CLOCK),
        ("m17", analyser.NO_SYNC),  # its preamble is a 2400 Hz tone, but nothing on a dPMR grid passes a CRC
        ("p25", analyser.NO_CLOCK),
        ("dmr", analyser.NO_CLOCK),
        ("fsk2", analyser.NO_SYNC),  # 1200 Bd two-level data has a 2400 Hz line
        ("dead", analyser.NO_CLOCK),
        ("noise", analyser.NO_CLOCK),
    ],
)
def test_the_gate_turns_other_modes_away(tmp_path, scene, reason):
    rng = np.random.default_rng(5)
    quiet, loud = rng.normal(0, 1, (2, FS // 2)), rng.normal(0, 30, (2, FS))
    iq = {
        "fm": lambda: synthetic.fm_voice(1.0),
        "nxdn48": lambda: synthetic.nxdn_voice(3),
        "nxdn96": lambda: synthetic.nxdn_voice(3, rate=96, mode=2),
        "m17": lambda: lab_capture("ideal"),
        "p25": lambda: synthetic.p25_voice(1),
        "dmr": lambda: synthetic.dmr_voice(3),
        "fsk2": lambda: synthetic.fsk_frame(resolve_profile("bk4819-2fsk@1"), 44, 3, 1200),
        "dead": lambda: synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4),
        "noise": lambda: synthetic.to_u8(
            np.concatenate([quiet[0] + 1j * quiet[1], loud[0] + 1j * loud[1], quiet[0] + 1j * quiet[1]])
        ),
    }[scene]()
    result = measure(tmp_path, iq)
    assert isinstance(result, Skipped), result["values"]
    assert result.reason == reason


@pytest.mark.parametrize("module", [nxdn, dmr, m17, p25])
@pytest.mark.parametrize("plain", [False, True])
def test_no_other_digital_mode_fires_on_dpmr(tmp_path, module, plain):
    result = measure(tmp_path, synthetic.dpmr_voice(frames=reference_call(4)[0], plain_rrc=plain), module=module)
    assert isinstance(result, Skipped), result["values"]


def test_analyse_as_dpmr_gives_a_diagnostic_when_there_is_no_sync(tmp_path):
    result = measure(tmp_path, synthetic.nxdn_voice(3), expect=True)
    v = result["values"]
    assert v["sync"] is False and v["dpmr_frames"] == 0 and "No dPMR frame sync was found." in result["notes"]
    assert "dpmr_called" not in v and "dpmr_colour_code" not in v and "ber_est" not in v


# --- voice ----------------------------------------------------------------------------------------------------------


def decoder_for(tmp_path):
    return decoders.validate("dpmr", setting(fake_decoder(tmp_path, name="fake-dpmr"), 30))


def test_the_owners_decoder_decodes_the_voice(tmp_path):
    result = measure(
        tmp_path,
        synthetic.dpmr_voice(frames=reference_call(2)[0]),
        n=1,
        frames_dir=tmp_path / "dpmr",
        voice_dir=tmp_path / "dpmr",
        decoder=decoder_for(tmp_path),
    )
    v = result["values"]
    assert v["voice_decoded"] is True and v["voice_codec"] == 2450 and v["voice_decoder"] == "fake-dpmr"
    assert v["voice_frames"] == 32 and v["voice_frames_missing"] == 0 and v["voice_s"] == pytest.approx(0.64)
    assert v["voice_file"] == "dpmr/k01-voice.wav" and (tmp_path / "dpmr" / "k01-voice.wav").is_file()
    voice_map = result["voice_map"]
    assert [run["state"] for run in voice_map["transmissions"][0]["runs"]].count("decoded") >= 1
    assert voice_map["voice_timeline_file"] == "dpmr/k01-listen.wav"


def test_no_decoder_is_a_plain_message(tmp_path):
    result = measure(tmp_path, synthetic.dpmr_voice(frames=reference_call(2)[0]), n=1, frames_dir=tmp_path / "dpmr")
    assert "voice_decoded" not in result["values"] and result["values"]["dpmr_voice_frames"] == 32
    assert result["voice_map"]["transmissions"][0]["reason"] == "No dPMR voice decoder is configured."


def test_a_failing_decoder_leaves_the_rest_of_the_result(tmp_path):
    decoder = decoders.validate("dpmr", setting(fake_decoder(tmp_path, "exit"), 30))
    v = measure(
        tmp_path, synthetic.dpmr_voice(frames=reference_call(2)[0]), n=1, frames_dir=tmp_path / "dpmr", decoder=decoder
    )["values"]
    assert (
        v["voice_decoded"] is False and "dPMR voice decoder" in v["voice_reason"] and v["dpmr_called"] == "Common ID 1"
    )


@pytest.mark.parametrize(
    ("call", "word", "frames_written"),
    [
        ({"version": 3}, "not marked as standard content", True),  # where a maker's scrambling or encryption sits
        ({"version": 1}, "not marked as standard content", True),
        ({"mode": 2}, "carries data (data type 1)", False),
        ({"mode": 3}, "carries data (data type 2)", False),
        ({"mode": 4}, "carries data (packet data)", False),
    ],
)
def test_voice_that_is_not_plain_voice_is_never_handed_to_the_decoder(tmp_path, call, word, frames_written):
    ran = tmp_path / "ran"
    script = tmp_path / "tell-tale"
    script.write_text(f"#!/bin/sh\ntouch {ran}\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    result = measure(
        tmp_path,
        synthetic.dpmr_voice(frames=reference_call(2, **call)[0]),
        n=1,
        frames_dir=tmp_path / "dpmr",
        voice_dir=tmp_path / "dpmr",
        decoder=decoders.validate("dpmr", setting(script, 30)),
    )
    v = result["values"]
    assert not ran.exists() and not (tmp_path / "dpmr" / "k01-voice.wav").exists()
    assert word in result["voice_map"]["transmissions"][0]["reason"]
    assert (tmp_path / "dpmr" / "1.frames").is_file() is frames_written
    if frames_written:
        assert v["voice_decoded"] is False and word in v["voice_reason"]
        assert any("was not handed to the decoder" in note for note in result["notes"])
    else:
        assert "voice_decoded" not in v and "dpmr_voice_frames" not in v


def test_appended_data_frames_are_erasures_not_voice(tmp_path):
    rng = np.random.default_rng(4)
    voice, _ = ref.call(rng, 1, mode=5, sld=0b00000_00_0010_1_000000)
    data, _ = ref.call(rng, 1, mode=5, sld=0b00000_11_0010_1_010100)
    parts = [*voice[:3], *data[3:5], *voice[1:5], voice[-1]]  # voice, voice, data, data, then a superframe of voice
    measure(tmp_path, synthetic.dpmr_voice(frames=parts), n=1, frames_dir=tmp_path / "dpmr")
    data = (tmp_path / "dpmr" / "1.frames").read_bytes()
    assert [data[i] for i in range(0, len(data), 10)] == [0] * 8 + [1] * 8 + [0] * 16


# --- a run, and the two radios --------------------------------------------------------------------------------------


def test_a_run_writes_dpmr_json_the_summary_row_and_the_frames(tmp_path):
    iq = np.concatenate(
        [synthetic.dpmr_voice(frames=reference_call(2)[0]), synthetic.nxdn_voice(2), synthetic.fm_voice(1.0)]
    )
    folder = analyse_to(tmp_path, iq)
    body = load(folder, "dpmr.json")
    assert list(body["keyups"]) == ["1"]
    assert body["skipped"] == {"2": analyser.NO_SYNC, "3": analyser.NO_CLOCK}
    light = body["keyups"]["1"]
    assert light["series"] == [] and light["series_file"] == "dpmr/k01.json" and "density" not in light
    assert (rev_dir(folder) / "dpmr" / "1.frames").is_file() and (rev_dir(folder) / "dpmr" / "1.json").is_file()
    rows = load(folder, "summary.json")["keyups"]
    assert [row["decode_mode"]["mode"] for row in rows] == ["dpmr", "nxdn", "fm"]
    assert rows[0]["decode_mode"]["values"]["dpmr_called"] == "Common ID 1"
    assert rows[0]["eye"]["eye_mode"] == "dpmr" and rows[0]["eye"]["outer_hz"] == pytest.approx(1050, rel=0.03)
    assert list(load(folder, "nxdn.json")["keyups"]) == ["2"]  # NXDN did not fire on dPMR
    assert load(folder, "fm.json")["skipped"]["1"] == "dPMR frame sync on this key-up"
    for name in ("dmr", "m17", "p25"):
        assert load(folder, f"{name}.json")["keyups"] == {}
    # The JSON and CSV exports carry the dPMR readings on the dPMR row only.
    exported = build_results(folder, 1)
    assert exported["keyups"][0]["values"]["dpmr"]["values"]["dpmr_own_id"] == "0x01FFFF"
    assert "dpmr" not in exported["keyups"][1]["values"]
    table = list(csv.DictReader(io.StringIO(keyups_csv(exported))))
    assert (table[0]["dpmr_colour_code"], table[0]["dpmr_called"], table[0]["dpmr_called_id"]) == (
        "577577",
        "Common ID 1",
        "0x01FFFF",
    )
    assert (table[0]["dpmr_frames"], table[0]["dpmr_mode"], table[0]["dpmr_standard_read"]) == ("8", "voice", "true")
    assert float(table[0]["dpmr_outer_hz"]) == rows[0]["eye"]["outer_hz"]
    assert [row["dpmr_colour_code"] for row in table[1:]] == ["", ""] and table[1]["nxdn_rate"] == "48"


def run_fixture(tmp_path, name, **kw):
    iq, spec = load_fixture(name)
    folder = analyse_to(tmp_path, iq, sample_rate=spec["sample_rate"], offset_hz=spec["offset_hz"], **kw)
    return folder


def test_the_dm1701_sends_plain_rrc_and_decodes_whole(tmp_path):
    """Hardware, not our own model: a whole 2.1 s key-up from a Baofeng DM-1701 (RadioFoundry firmware) on dPMR446
    channel 1. Its pulse is plain RRC: the standard eye is nearly closed and the plain one open. Every frame is still
    read through the standard filter, with 15 signalling errors that plain RRC does not make, and the result says
    the transmitter looks off standard."""
    folder = run_fixture(tmp_path, "dpmr-dm1701-short")
    row = load(folder, "summary.json")["keyups"][0]
    assert "analyse_as" not in row and row["decode_mode"]["mode"] == row["eye"]["eye_mode"] == "dpmr"
    result = load(folder, "dpmr/k01.json")
    v = result["values"]
    assert v["dpmr_frames"] == v["dpmr_frames_expected"] == v["dpmr_cch_ok"] == 24
    assert (v["dpmr_header_ok"], v["dpmr_end_ok"]) == (2, 2)
    assert (v["dpmr_colour_code"], v["dpmr_colour_number"], v["dpmr_colour_group"]) == ("577577", 1, "A")
    assert (v["dpmr_called"], v["dpmr_called_id"], v["dpmr_own"], v["dpmr_own_id"]) == (
        "Common ID 1",
        "0x01FFFF",
        "Common ID 1",
        "0x01FFFF",
    )
    assert (v["dpmr_mode"], v["dpmr_format"], v["dpmr_version"]) == ("voice", "peer-to-peer", 0)
    assert v["dpmr_shaping"] == "plain_rrc" and v["dpmr_standard_read"] is True
    assert v["eye_open"] < 0.3 and v["plain_rrc_eye_open"] > 0.55  # the headline stays the standard view
    assert analyser.PLAIN_NOTE in result["notes"] and v["dpmr_voice_frames"] == 96
    # The standard filter misreads this radio where plain RRC does not: that is the reading, not hidden.
    assert (v["ber_errors"], v["ber_bits"], v["dpmr_colour_errors"]) == (15, 2712, 15)
    assert (v["plain_rrc_ber_errors"], v["plain_rrc_ber_bits"], v["plain_rrc_frames"]) == (0, 2712, 24)
    assert "Signalling errors: 0.55 % through the standard filter (15 of 2712 bits)" in " ".join(result["notes"])
    for name in ("nxdn", "dmr", "m17", "p25"):
        assert load(folder, f"{name}.json")["keyups"] == {}


def test_the_dm32_is_near_the_standard_and_does_not_look_perfect(tmp_path):
    """The DM-32UV is close to the standard pulse but has real transmit noise: it decodes through the standard filter
    with an eye around 0.4, not a clean one."""
    folder = run_fixture(tmp_path, "dpmr-dm32-short", only="dpmr")
    v = load(folder, "dpmr/k01.json")["values"]
    assert v["dpmr_frames"] == v["dpmr_frames_expected"] == v["dpmr_cch_ok"] and v["dpmr_frames"] >= 16
    assert v["dpmr_header_ok"] == 2 and v["dpmr_end_ok"] == 0  # the cut ends before the end frame
    assert (v["dpmr_colour_code"], v["dpmr_called"], v["dpmr_own"]) == ("577577", "Common ID 1", "Common ID 1")
    assert (v["dpmr_shaping"], v["dpmr_standard_read"], v["ber_errors"]) == ("spec", True, 0)
    assert 0.25 < v["eye_open"] < 0.55 and v["eye_snr_db"] < 16
    assert v["outer_hz"] == pytest.approx(1053, rel=0.04) and v["plain_rrc_eye_open"] < v["eye_open"]


def test_a_weak_raw_clock_is_still_detected_as_dpmr(tmp_path):
    """The end of key-up 3 of the owner's second capture: the DM-32's standard pulse under speech leaves a 2400 Bd
    line on the raw discriminator too weak for a clock gate (5 times the median; 10 is needed), but dPMR finds its
    clock through the receive filter and confirms it on the frame grid. The cut has no header, so the IDs are put
    together from the control channel's halves."""
    folder = run_fixture(tmp_path, "dpmr-dm32-weak-clock")
    v = load(folder, "dpmr/k01.json")["values"]
    assert v["symbol_line"] < 10 and v["dpmr_frames"] == v["dpmr_frames_expected"] == v["dpmr_cch_ok"] == 25
    assert (v["dpmr_header_ok"], v["dpmr_end_ok"], v["dpmr_ids_from"]) == (0, 2, "cch")
    assert (v["dpmr_shaping"], v["dpmr_called"], v["dpmr_own"]) == ("spec", "Common ID 1", "Common ID 1")
    assert v["ber_est"] < 0.005 and v["dpmr_voice_frames"] == 100
    assert load(folder, "summary.json")["keyups"][0]["decode_mode"]["mode"] == "dpmr"
    for name in ("nxdn", "dmr", "m17", "p25"):
        assert load(folder, f"{name}.json")["keyups"] == {}


def test_a_project_without_a_dpmr_entry_detects_and_one_can_turn_it_off_or_expect_it(tmp_path):
    from tests.test_project_schema import MINIMAL
    from workbench.analysis.builtins import MODES, intent
    from workbench.project.schema import BUILTIN_ANALYSERS, Manifest

    assert "dpmr" in MODES and "dpmr" in BUILTIN_ANALYSERS
    assert intent("dpmr", {}) == "detect" and intent("dpmr", {"fm": {"mode": "off"}}) == "detect"
    for mode in ("off", "detect", "expect"):
        manifest = Manifest.model_validate({**MINIMAL, "analysers": {"dpmr": {"mode": mode}}})
        assert manifest.analysers["dpmr"].mode == mode
    iq = np.concatenate([synthetic.dpmr_voice(frames=reference_call(2)[0]), synthetic.nxdn_voice(2)])
    off = analyse_to(tmp_path / "off", iq, manifest={"analysers": {"dpmr": {"mode": "off"}}}, export=False)
    assert not (rev_dir(off) / "dpmr.json").exists()
    assert load(off, "summary.json")["keyups"][0]["decode_mode"]["mode"] != "dpmr"
    expected = analyse_to(tmp_path / "expect", iq, manifest={"analysers": {"dpmr": {"mode": "expect"}}}, export=False)
    body = load(expected, "dpmr.json")
    assert body["skipped"] == {} and body["keyups"]["1"]["values"]["dpmr_frames"] == 8
    assert body["keyups"]["2"]["values"]["sync"] is False  # the NXDN key-up: a diagnostic, not a reading
    assert [row["decode_mode"]["mode"] for row in load(expected, "summary.json")["keyups"]] == ["dpmr", "nxdn"]
