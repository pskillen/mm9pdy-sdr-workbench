"""The SDK's self-test helpers: `make_keyup` with built-ins and references, and the project's references in a self-test."""

import json
import os
import subprocess
import sys

import pytest
from fsk4_helpers import lab_capture
from project_helpers import UV5R, copy_project, edit_manifest
from test_selftest import run, write_test

from workbench.sdk import SdkError, synthetic


def test_make_keyup_runs_m17_when_it_is_named_and_not_otherwise():
    iq = lab_capture("ideal")
    keyup, _ = synthetic.make_keyup(iq)
    assert sorted(keyup.values) == ["fsk2", "levels"]
    keyup, _ = synthetic.make_keyup(iq, builtins=("levels", "m17"))
    assert sorted(keyup.values) == ["levels", "m17"]
    eye = keyup.values["m17"]
    assert eye["mode"] == "4fsk" and eye["m17_src"] == "MM9PDY" and eye["decisions_reliable"] is True


def test_make_keyup_matches_the_worker_for_m17_values(tmp_path):
    """The values a test sees are the ones a run stores for the same key-up."""
    # Codec 2's random phase runs on within a process, so a warm process (an xdist worker, or the rest of a serial
    # suite) shifts the voice levels past the tolerances below. The comparison itself runs in a fresh process.
    if os.environ.get("WORKBENCH_M17_MATCH_CHILD") != "1":
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_XDIST")}
        env["WORKBENCH_M17_MATCH_CHILD"] = "1"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                f"{__file__}::test_make_keyup_matches_the_worker_for_m17_values",
            ],
            env=env,
            check=True,
        )
        return

    from fsk4_helpers import analyse_to, load

    iq = lab_capture("ideal")
    folder = analyse_to(tmp_path, iq, name="same")
    stored = load(folder, "m17.json")["keyups"]["1"]["values"]
    keyup, _ = synthetic.make_keyup(iq, builtins=("m17",))
    got = keyup.values["m17"]
    # The harness has nowhere to write the voice WAV, and Codec 2's random phase runs on within a process, so the
    # voice level readings may differ slightly between two decodes in one process.
    soft = {
        "voice_file",
        "voice_mp3_file",
        "voice_rms_dbfs",
        "voice_low_share",
        "voice_peak_dbfs",
        "voice_active_share",
    }
    assert {k: v for k, v in got.items() if k not in soft} == {k: v for k, v in stored.items() if k not in soft}
    assert got["voice_file"] is None and got["voice_mp3_file"] is None
    for key in soft - {"voice_file", "voice_mp3_file"}:
        assert got[key] == pytest.approx(
            stored[key], abs=3.0 if key == "voice_peak_dbfs" else 1.0 if key.endswith("dbfs") else 0.05
        )


def test_a_keyup_the_fsk4_gate_turns_away_has_no_fsk4_value_as_in_a_run():
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=45, seed=3)
    keyup, _ = synthetic.make_keyup(voice, builtins=("levels", "fsk4"))
    assert "fsk4" not in keyup.values and "levels" in keyup.values


def test_every_builtin_can_be_named_and_an_unknown_one_is_refused():
    iq = lab_capture("ideal")
    keyup, _ = synthetic.make_keyup(iq, builtins=("levels", "spectra", "audio", "fsk2", "fsk4"))
    assert sorted(keyup.values) == ["audio", "fsk2", "fsk4", "levels", "spectra"]
    with pytest.raises(ValueError, match="unknown built-in analyser 'fsk9'"):
        synthetic.make_keyup(iq, builtins=("fsk9",))


def test_references_given_to_make_keyup_reach_ctx_reference(tmp_path):
    table = tmp_path / "table.txt"
    table.write_text("1 2 3", encoding="utf-8")
    _, ctx = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0), references={"table": table})
    assert ctx.reference("table") == table and ctx.references == {"table": table}
    with pytest.raises(SdkError, match="No reference named 'other'"):
        ctx.reference("other")
    with pytest.raises(ValueError, match="reference 'gone'"):
        synthetic.make_keyup(
            synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0), references={"gone": tmp_path / "gone.txt"}
        )


def test_without_selftest_there_are_no_references_and_no_project_folder():
    _, ctx = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0))
    assert ctx.references == {} and ctx.project_dir is None


SELFTEST = """import unittest

from workbench.sdk import synthetic


class T(unittest.TestCase):
    def test_reference_and_folder(self):
        keyup, ctx = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0))
        self.assertEqual(ctx.reference("table").read_text(encoding="utf-8"), "lab table")
        self.assertTrue((ctx.project_dir / "project.json").is_file())
        self.assertTrue(ctx.reference("table").is_relative_to(ctx.project_dir))
"""


def _project_with_reference(tmp_path, relative="data/table.txt"):
    folder = copy_project(UV5R, tmp_path / "project")
    (folder / "data").mkdir()
    (folder / "data" / "table.txt").write_text("lab table", encoding="utf-8")
    edit_manifest(
        folder, lambda manifest: manifest["analysers"]["fsk_frame_timing"].update(references={"table": relative})
    )
    write_test(folder, "fsk_frame_timing", SELFTEST)
    return folder


def test_a_selftest_sees_the_projects_references_through_ctx(tmp_path, capsys):
    folder = _project_with_reference(tmp_path)
    assert run(tmp_path, "selftest", str(folder)) == 0, capsys.readouterr().out


def test_the_guides_fsk4_example_call_reads_an_open_eye():
    iq = synthetic.fsk4_burst(0.5, 0.3, snr_db=35)
    keyup, _ = synthetic.make_keyup(iq, builtins=("levels", "fsk4"))
    assert keyup.values["fsk4"]["eye_open"] > 0.5


PARITY = """import unittest

from workbench.sdk import synthetic

TONE = dict(seconds_on=1.0, pad=0.4, offset_hz=0.0, deviation_hz=2400.0, tone_hz=2400.0, amp=40, sigma=1.0, seed=2)


class T(unittest.TestCase):
    def test_options_and_builtin_options_come_from_the_project(self):
        keyup, ctx = synthetic.make_keyup(synthetic.tone_burst(**TONE), builtins="all")
        self.assertEqual(ctx.options, {"answer": 42})
        EXPECTED_MEASUREMENT

    def test_what_the_test_passes_wins(self):
        keyup, ctx = synthetic.make_keyup(
            synthetic.tone_burst(**TONE), builtins="all", options={"x": 1}, builtin_options={"fsk4": {"protocol": "auto"}}
        )
        self.assertEqual(ctx.options, {"x": 1})
        EXPECTED_MODE
"""


@pytest.mark.parametrize(
    ("settings", "expect"),
    [
        pytest.param({"fsk4": {"options": {"protocol": "m17"}}}, False, id="legacy-hint"),
        pytest.param({"m17": {}}, False, id="legacy-entry"),
        pytest.param({"m17": {"mode": "expect"}}, True, id="expect"),
    ],
)
def test_a_selftest_sees_the_projects_options_and_builtin_options(tmp_path, capsys, settings, expect):
    folder = _project_with_reference(tmp_path)

    def change(manifest):
        manifest["analysers"]["fsk_frame_timing"]["options"] = {"answer": 42}
        manifest["analysers"].update(settings)

    edit_manifest(folder, change)
    expected = 'self.assertIn("m17", keyup.values)' if expect else 'self.assertNotIn("m17", keyup.values)'
    measurement = 'self.assertEqual(keyup.values["m17"]["protocol"], "m17")' if expect else expected
    source = PARITY.replace("EXPECTED_MODE", expected).replace("EXPECTED_MEASUREMENT", measurement)
    write_test(folder, "fsk_frame_timing", source)
    assert run(tmp_path, "selftest", str(folder)) == 0, capsys.readouterr().out


def test_builtins_all_runs_every_builtin_and_references_merge_over_the_projects(tmp_path, monkeypatch):
    kept = tmp_path / "kept.txt"
    kept.write_text("k", encoding="utf-8")
    new = tmp_path / "new.txt"
    new.write_text("n", encoding="utf-8")
    monkeypatch.setenv("WORKBENCH_SELFTEST", json.dumps({"references": {"kept": str(kept), "both": str(kept)}}))
    keyup, ctx = synthetic.make_keyup(lab_capture("ideal"), builtins="all", references={"both": new})
    assert sorted(keyup.values) == ["audio", "fsk2", "fsk4", "levels", "m17", "spectra"]
    assert ctx.references == {"kept": kept, "both": new}


def test_a_builtin_that_raises_gives_no_values_and_a_warning(monkeypatch):
    from workbench.analysis.builtins import fsk2

    def boom(*args, **kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr(fsk2, "run", boom)
    with pytest.warns(UserWarning, match="built-in fsk2 failed"):
        keyup, _ = synthetic.make_keyup(synthetic.tone_burst(0.5, 0.3, 0.0, 300.0, 1000.0))
    assert sorted(keyup.values) == ["levels"]


def test_a_selftest_with_a_reference_that_is_not_there_fails_with_the_reason(tmp_path, capsys):
    folder = _project_with_reference(tmp_path, "data/missing.txt")
    assert run(tmp_path, "selftest", str(folder)) == 1
    assert "reference table" in capsys.readouterr().out


def test_fm_expect_measures_a_signal_detect_skips(monkeypatch):
    from workbench.dsp import fm as dsp

    monkeypatch.setattr(dsp, "tone_share", lambda *_: 0.0)
    monkeypatch.setattr(dsp, "clock_line", lambda *_: 30.0)
    iq = synthetic.fm_voice(0.7)
    detected, _ = synthetic.make_keyup(iq, builtins="all")
    named, _ = synthetic.make_keyup(iq, builtins=("fm",))
    expected, _ = synthetic.make_keyup(iq, builtins="all", builtin_options={"fm": {"mode": "expect"}})
    assert "fm" not in detected.values
    assert "fm" in named.values and "fm" in expected.values


def test_all_passes_confirmed_digital_sync_to_fm(monkeypatch):
    from workbench.analysis.builtins import fm
    from workbench.analysis.builtins.fsk4 import Skipped

    original = fm.run
    seen = []

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        seen.append((kwargs, result))
        return result

    monkeypatch.setattr(fm, "run", record)
    keyup, _ = synthetic.make_keyup(lab_capture("ideal"), builtins="all")
    assert "m17" in keyup.values and "fm" not in keyup.values
    assert seen[0][0]["synced_modes"] == ("m17",)
    assert isinstance(seen[0][1], Skipped) and "M17 frame sync" in seen[0][1].reason


def test_project_limits_apply_to_digital_selftest_diagnostics(tmp_path, monkeypatch):
    from workbench.cli import _builtin_options
    from workbench.project.loader import read_project

    names = ("m17", "dmr", "nxdn", "dpmr", "p25")
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            {name: {"mode": "expect", "options": {"max_analysed_s": 1.5}} for name in names}
        ),
    )
    project, problems = read_project(folder)
    assert project is not None and not problems
    monkeypatch.setenv(synthetic.SELFTEST_ENV, json.dumps({"builtin_options": _builtin_options(project)}))

    iq = synthetic.tone_burst(4.0, 2.0, 100.0, 1000.0, 300.0, amp=50)
    keyup, _ = synthetic.make_keyup(iq, builtins=names)
    for name in names:
        assert keyup.values[name]["sync"] is False
        assert keyup.values[name]["analysed_s"] == 1.5
