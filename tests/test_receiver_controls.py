"""Known on-air bits through real quantisation, detection, slicing and protocol measurement."""

import binascii

import numpy as np
import pytest

from tests import reference_modulation as ref
from workbench.analysis import keyup_audio, stream
from workbench.analysis.builtins import dmr, fsk2, fsk4, m17, nxdn, p25
from workbench.dsp import dmr as dmr_dsp
from workbench.dsp import m17 as m17_dsp
from workbench.dsp import nxdn as nxdn_dsp
from workbench.dsp import p25 as p25_dsp
from workbench.profiles import resolve_profile
from workbench.sdk import synthetic


def _load(tmp_path, iq, threshold=10):
    path = tmp_path / "iq.u8"
    iq.tofile(path)
    det = stream.detect(path, ref.FS, ref.IF, threshold_db=threshold)
    (key,) = det.keyups
    return keyup_audio.load(det, key, path)


def _observe(monkeypatch, mode, frames, *, last=False):
    """Compare the actual slicer output, including bits outside the BER denominator. NXDN reads the key-up through
    two receive filters, the standard one first: `last` observes the plain RRC comparison instead."""
    errors = []
    if mode == "dmr":
        real = dmr_dsp._ber

        def count(bursts, result):
            for burst, expected in zip(bursts, frames, strict=True):
                symbols = np.array([1, 3, -1, -3])[expected]
                errors.append(np.count_nonzero(symbols != burst["symbols"]))
            return real(bursts, result)

        monkeypatch.setattr(dmr_dsp, "_ber", count)
    elif mode == "m17":
        real = m17_dsp.decode_frame

        # Several timing trials can decode. Compare only the retained frames.
        decisions = {}
        original = m17._frame_values

        def count(data):
            frame = real(data)
            decisions[id(frame)] = np.unpackbits(np.frombuffer(data, "u1")).reshape(-1, 2) @ [2, 1]
            return frame

        def selected(result, duration):
            for frame in result["frames"]:
                if frame["kind"] in ("LSF", "stream"):
                    expected = frames[frame.get("number", -1) + 1]
                    errors.append(np.count_nonzero(decisions[id(frame)] != expected))
            return original(result, duration)

        monkeypatch.setattr(m17_dsp, "decode_frame", count)
        monkeypatch.setattr(m17, "_frame_values", selected)
    else:
        modem = p25_dsp if mode == "p25" else nxdn_dsp
        real = modem.inspect

        def count(dibits):
            found = real(dibits)
            if found and len(found["frames"]) == len(frames) and (last or not errors):
                errors.clear()
                for frame, expected in zip(found["frames"], frames, strict=True):
                    at = frame["start"]
                    errors.append(np.bitwise_count(dibits[at : at + len(expected)] ^ expected).sum())
            return found

        monkeypatch.setattr(modem, "inspect", count)
    return errors


@pytest.mark.parametrize(
    "mode,shape,tone",
    [
        ("nx48", "sinc", 1336.90),
        ("nx96", "sinc", 3055.77),
        ("nx48", "rrc", 1484.92),
        ("nx96", "rrc", 3394.11),
        ("dmr", "rrc", 2749.23),
        ("m17", "rrc50", 3394.11),
        ("p25", "c4fm", 2827.43),
    ],
)
@pytest.mark.parametrize("scale", [0.8, 1, 1.3])
def test_matched_deviation_and_all_air_bits(tmp_path, monkeypatch, mode, shape, tone, scale):
    outer = ref.NOM[mode]
    hz, _ = ref.shape_hz(np.tile([outer, outer, -outer, -outer], 64), 100 if mode == "nx48" else 50, shape)
    assert hz.max() == pytest.approx(tone, abs=0.01)
    frames = ref.air(mode, 7)
    plain = mode.startswith("nx") and shape == "rrc"
    errors = _observe(monkeypatch, mode, frames, last=plain)
    audio = _load(tmp_path, ref.signal(mode, frames, shape, scale))
    analyser = {"nx48": nxdn, "nx96": nxdn, "m17": m17, "dmr": dmr, "p25": p25}[mode]
    values = analyser.run(audio)["values"]
    prefix = "plain_rrc_" if plain else ""
    if mode == "p25":
        assert values["eye_open"] > 0.9 and values["eye_open"] > values["plain_rrc_eye_open"]
    if mode.startswith("nx"):
        assert values["nxdn_standard_read"] is True and "nxdn_decode_view" not in values
        assert values["nxdn_shaping"] == ("plain_rrc" if plain else "spec")
    assert values[prefix + "outer_hz"] == pytest.approx(outer * scale, rel=0.01)
    assert values[prefix + "inner_hz"] == pytest.approx(outer * scale / 3, rel=0.01)
    assert values["dmr_bursts" if mode == "dmr" else analyser.NAME + "_frames"] == len(frames)
    assert values[prefix + "ber_est"] == 0 and len(errors) >= len(frames) and not any(errors)
    if plain:
        # The matched figures above are the comparison's. What is reported is the standard filter's reading of the
        # same key-up: every frame, and at NXDN48 the errors the mismatched pulse really costs.
        assert values["plain_rrc_frames"] == len(frames) and values["ber_bits"] == values["plain_rrc_ber_bits"]
        assert (values["ber_errors"] > 0) == (mode == "nx48")


@pytest.mark.parametrize("db,seed", [(30, 7), (10, 7), (10, 17), (10, 27)])
def test_p25_checked_recovery_and_weak_slicing(tmp_path, monkeypatch, db, seed):
    frames = ref.air("p25", seed)
    errors = _observe(monkeypatch, "p25", frames)
    audio = _load(tmp_path, ref.signal("p25", frames, "c4fm", db=db, seed=seed), 4 if db == 10 else 10)
    v = p25.run(audio)["values"]
    assert v["p25_frames"] == len(errors) == 6
    assert sum(errors) < 20 if db == 10 else sum(errors) == 0
    assert p25.run(audio, expect=True)["values"]["p25_frames"] == 6


def test_generic_2400_clock_under_discriminator_noise(tmp_path):
    symbols = np.random.default_rng(2).choice([1, 3, -1, -3], 2400)
    hz, _ = ref.shape_hz(symbols * 350, 100, "rrc")
    iq = _record(hz, 30)
    v = fsk4.run(_load(tmp_path, iq))["values"]
    assert v["baud"] == 2400 and v["outer_hz"] == pytest.approx(1050, rel=0.02)


def _record(hz, db):
    wave = np.pad(np.exp(2j * np.pi * np.cumsum(hz) / ref.FS), ref.FS // 4)
    wave *= np.exp(2j * np.pi * ref.IF * np.arange(len(wave)) / ref.FS)
    rng = np.random.default_rng(954)
    wave += (rng.normal(size=len(wave)) + 1j * rng.normal(size=len(wave))) * np.sqrt(ref.FS / 25000) * 10 ** (-db / 20)
    return synthetic.to_u8(32 * wave)


@pytest.mark.parametrize("baud", [450, 700, 1200])
def test_passing_trial_does_not_set_the_eye_clock(tmp_path, baud):
    raw = bytes([1, 44, 7, 0]) + b"BENCH".ljust(40)
    packet = b"\x55" * 16 + bytes.fromhex("3072576c") + raw + binascii.crc_hqx(raw, 65535).to_bytes(2, "big") + bytes(2)
    bits = np.unpackbits(np.frombuffer(packet, "u1")).astype(float)
    y = bits[np.arange(int(len(bits) * ref.FS / baud)) * baud // ref.FS]
    audio = _load(tmp_path, _record(2100 * (2 * y - 1) + 150, 40))
    v = fsk2.run(audio, [resolve_profile("bk4819-2fsk@1")])["values"]
    assert v["crc_ok"] and v["eye_open"] > 0.9
    assert v["bit_rate"] == pytest.approx(baud, abs=0.1)
    assert v["decode_bit_rate"] != v["bit_rate"]


@pytest.mark.parametrize("baud,shape,outer", [(2400, "sinc", 1050), (2400, "rrc", 1050), (4800, "rrc50", 2400)])
def test_generic_matched_pulse(tmp_path, baud, shape, outer):
    symbols = np.random.default_rng(2).choice([1, 3, -1, -3], baud)
    hz, _ = ref.shape_hz(symbols * outer / 3, ref.FS // baud, shape)
    v = fsk4.run(_load(tmp_path, _record(hz, 50)))["values"]
    prefix = "shaped_" if shape == "sinc" else ""
    assert v[prefix + "outer_hz"] == pytest.approx(outer, rel=0.01)
    assert v[prefix + "inner_hz"] == pytest.approx(outer / 3, rel=0.01)
    assert v[prefix + "eye_open"] > 0.9
    if baud == 2400:
        assert (v["shaped_eye_open"] > v["eye_open"]) is (shape == "sinc")


@pytest.mark.parametrize(
    "probe,errors,bits,zeros,first,sacch",
    [
        ("pattern", 280, 27168, 30, 280, 0),
        ("pattern-sac", 0, 27168, 30, 0, 0),
        ("pattern-fac", 280, 28968, 0, 280, 0),
        ("sa1", 30, 7248, 0, 0, 30),
        ("voice1", 0, 7248, 0, 0, 0),
        ("drop", 0, 7188, 1, 0, 0),
    ],
)
def test_nxdn_signalling_coverage(probe, errors, bits, zeros, first, sacch):
    frames = ref.air("nx96", 7, probe)
    found = nxdn_dsp.inspect(np.concatenate(frames))
    assert found["ber"] == (errors, bits, len(frames))
    parts = found["ber_parts"]
    assert parts["sacch"] == (sacch, (len(frames) - zeros) * 60, zeros)
    assert found["zero_sacch"] == zeros
    assert parts["facch1_first"][0] == first and parts["facch1_second"][0] == 0
    assert parts["sync"] == (0, 20 * len(frames), 0)
    assert parts["lich_filler"] == (0, 8 * len(frames), 0)


def test_inverse_sinc_is_not_identified_as_plain(tmp_path):
    frames = ref.air("nx96", 7)
    v = nxdn.run(_load(tmp_path, ref.signal("nx96", frames, "inv")))["values"]
    assert "nxdn_shaping" not in v and v["nxdn_eye_margin"] > 0
    # Only the plain RRC comparison frames this pulse: the key-up is NXDN, with nothing read through the standard.
    assert v["nxdn_standard_read"] is False and v["plain_rrc_frames"] == len(frames)


@pytest.mark.parametrize("drop", [False, True])
def test_m17_preamble_is_not_a_lost_stream_frame(tmp_path, drop):
    frames = ref.air("m17", 7)
    if drop:
        frames[8] = np.random.default_rng(42).integers(0, 4, len(frames[8]))
    v = m17.run(_load(tmp_path, ref.signal("m17", frames, "rrc50")))["values"]
    assert v["m17_frames_expected"] == 20
    assert v["m17_frames"] == 19 - int(drop)
    assert v["m17_stream_missing"] == int(drop)


def test_p25_plain_rrc_mismatch(tmp_path):
    audio = _load(tmp_path, ref.signal("p25", ref.air("p25", 7), "rrc"))
    v = p25.run(audio)["values"]
    assert v["plain_rrc_eye_open"] > 0.9 and v["plain_rrc_eye_open"] > v["eye_open"] + 0.2
