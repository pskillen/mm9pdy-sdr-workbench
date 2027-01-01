"""From synthetic IQ through detection, manual choices, saved results and export."""

import csv
import io

import numpy as np
import pytest

from tests import reference_modulation, reference_ysf
from tests.fsk4_helpers import analyse_to, lab_capture, load
from workbench.analysis import keyup_audio, worker
from workbench.analysis.builtins import ysf
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.stream import detect
from workbench.sdk import synthetic
from workbench.store.export import build_results, keyups_csv


def heard(tmp_path, iq):
    path = tmp_path / "iq.u8"
    iq.tofile(path)
    det = detect(path, 240000, 50000)
    return keyup_audio.load(det, det.keyups[0], path)


@pytest.mark.parametrize("narrow", [False, True])
@pytest.mark.parametrize(("dt", "mode"), list(enumerate(["V/D 1", "Data FR", "V/D 2", "Voice FR"])))
def test_ysf_signalling_and_eye(tmp_path, dt, mode, narrow):
    result = ysf.run(heard(tmp_path, reference_ysf.capture(dt, narrow)))
    v = result["values"]
    assert v["sync"] and v["ysf_mode"] == mode and v["ysf_dg_id"] == 23
    assert v["ysf_frames"] == v["ysf_frames_expected"] == 8
    assert (v["ysf_headers"], v["ysf_communications"], v["ysf_terminators"]) == (1, 6, 1)
    assert v["ysf_src"] == "MM9PDY" and v["ysf_dst"] == "ALL"
    assert v["ysf_narrow"] is narrow
    assert v["outer_hz"] == pytest.approx(1350 if narrow else 2700, rel=0.02)
    assert v["inner_hz"] == pytest.approx(450 if narrow else 900, rel=0.02)
    assert v["ber_bits"] == 8 * 240 and v["ber_errors"] == 0
    assert [d["name"] for d in result["density"]] == ["raw", "ysf"]
    (frames,) = result["ysf_overs"]
    assert frames[0]["t0_s"] == pytest.approx(0.26, abs=0.001)
    assert frames[-1]["t0_s"] == pytest.approx(0.96, abs=0.001)
    assert "voice_file" not in v


def test_damaged_middle_and_signalling_error_coverage(tmp_path):
    frames = [reference_ysf.frame(fn=k, bad_fich=k == 2) for k in range(6)]
    frames[3][3] ^= 2
    frames[4][30] ^= 1
    iq = reference_modulation.signal("ysf", frames, "rrc")
    result = ysf.run(heard(tmp_path, iq), expect=True)
    v = result["values"]
    assert (v["ysf_frames"], v["ysf_frames_expected"], v["ber_bits"], v["ber_errors"]) == (5, 6, 1200, 2)
    assert v["ysf_src"] == "MM9PDY" and "ysf_downlink" not in v


@pytest.mark.parametrize(
    "factory",
    [synthetic.dmr_voice, synthetic.p25_voice, synthetic.nxdn_voice, lab_capture, lambda: synthetic.fm_voice(1.0)],
)
def test_other_modes_do_not_confirm_ysf(tmp_path, factory):
    audio = heard(tmp_path, factory())
    assert isinstance(ysf.run(audio), Skipped)
    assert ysf.run(audio, expect=True)["values"]["sync"] is False


def test_worker_and_targeted_analysis(tmp_path):
    iq = np.concatenate(
        [reference_ysf.capture(), reference_modulation.signal("p25", reference_modulation.air("p25", 3), "c4fm")]
    )
    folder = analyse_to(tmp_path, iq)
    light = load(folder, "ysf.json")["keyups"]["1"]
    assert light["series_file"] == "ysf/k01.json" and "ysf_overs" not in light
    full = load(folder, light["series_file"])
    assert len(full["ysf_overs"][0]) == 8
    assert "YSF" in load(folder, "fm.json")["skipped"]["1"]
    rows = load(folder, "summary.json")["keyups"]
    assert [r["decode_mode"]["mode"] for r in rows] == ["ysf", "p25"]
    assert rows[0]["eye"]["eye_mode"] == "ysf"
    assert rows[0]["decode_mode"]["values"]["ysf_src"] == "MM9PDY"
    worker.analyse_keyup(folder, 2, base_rev=1, number=2, analyser="ysf")
    assert load(folder, "ysf/k02.json", 2)["values"]["sync"] is False
    assert load(folder, "ysf/k01.json", 2) == full
    assert "2" in load(folder, "ysf.json")["skipped"]
    table = list(csv.DictReader(io.StringIO(keyups_csv(build_results(folder, 2)))))
    assert (table[0]["ysf_src"], table[0]["ysf_dg_id"], table[0]["ysf_frames"]) == ("MM9PDY", "23", "8")
    assert not table[1]["ysf_src"] and not table[1]["ysf_outer_hz"]


def test_sdk_off_and_duration_limit():
    iq = reference_ysf.capture(count=16)
    key, _ = synthetic.make_keyup(iq, builtins=("ysf",), builtin_options={"ysf": {"max_analysed_s": 1}})
    assert key.values["ysf"]["analysed_s"] == 1 and key.values["ysf"]["ysf_frames"] == 10
    key, _ = synthetic.make_keyup(iq, builtins=("ysf",), builtin_options={"ysf": {"mode": "off"}})
    assert "ysf" not in key.values


@pytest.mark.parametrize("outer", [1350, 1800, 2700])
def test_clock_recovery_in_noise(tmp_path, outer):
    frames = [reference_ysf.frame(0), *(reference_ysf.frame(fn=i % 6) for i in range(12)), reference_ysf.frame(2)]
    iq = reference_modulation.signal("ysf", frames, "rrc", scale=outer / 2700, db=18)
    audio = heard(tmp_path, iq)
    v = ysf.run(audio)["values"]
    assert v["ysf_frames"] == 14 and v["ysf_src"] == "MM9PDY"
    assert v["outer_hz"] == pytest.approx(outer, rel=0.02)
    assert v["symbol_rate_hz"] == pytest.approx(4800, abs=0.5)


@pytest.mark.parametrize(("dst", "label"), [("**********", "Group/CQ"), ("1234567890", "Radio ID or group")])
def test_cm1_group_or_legacy_ids(tmp_path, dst, label):
    v = ysf.run(heard(tmp_path, reference_ysf.capture(cm=1, dst=dst)))["values"]
    assert v["ysf_call"] == label and v["ysf_dst"] == dst


def test_joined_overs_keep_calls_and_capture_times_separate(tmp_path):
    path = tmp_path / "joined.u8"
    iq = np.concatenate([reference_ysf.capture(src="MM9PDY"), reference_ysf.capture(src="GM0XYZ", dg=9)])
    iq.tofile(path)
    det = detect(path, 240000, 50000, whole_capture=True)
    audio = keyup_audio.load(det, det.keyups[0], path)
    result = ysf.run(audio)
    first, second = result["ysf_overs"]
    assert result["values"]["ysf_src"] == first[0]["src"] == "MM9PDY"
    assert (second[0]["src"], second[0]["dg_id"]) == ("GM0XYZ", 9)
    assert second[0]["t0_s"] == pytest.approx(1.58, abs=0.001)
