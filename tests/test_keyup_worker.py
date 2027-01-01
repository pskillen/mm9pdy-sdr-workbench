"""One-key-up worker revisions and subsequent full re-analysis."""

import json
from dataclasses import replace

import numpy as np
import pytest
from plugin_helpers import make_project, with_project

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import build_run, lab_capture, load, rev_dir
from workbench.analysis import keyup_audio, worker
from workbench.analysis.builtins import m17
from workbench.analysis.builtins import nxdn as nxdn_analyser
from workbench.analysis.builtins import p25 as p25_analyser
from workbench.analysis.keyup_edits import CaptureGrid, EditError, KeyupEdits
from workbench.analysis.stream import detect, window_keyup
from workbench.sdk import synthetic


def _read_record(folder):
    return json.loads((folder / "run.json").read_text())


def _record(folder, record):
    (folder / "run.json").write_text(json.dumps(record))


def _row(folder, rev, number=2):
    return next(row for row in load(folder, "summary.json", rev)["keyups"] if row["n"] == number)


def _bytes(directory):
    return {item.relative_to(directory): item.read_bytes() for item in directory.rglob("*") if item.is_file()}


def _edit(folder, base, rev, analyser, **kwargs):
    return worker.analyse_keyup(folder, rev, base_rev=base, number=kwargs.pop("number", 2), analyser=analyser, **kwargs)


@pytest.fixture
def scene(tmp_path):
    folder = build_run(tmp_path, lab_capture("ideal"))
    worker.analyse_run(folder, 1)
    return folder


def test_apply_switch_and_clear_measure_only_the_target(scene, monkeypatch):
    base = _bytes(rev_dir(scene))
    calls = []
    measure = worker._measure_keyup

    def watch(det, keyup, iq, chosen, *args, **kwargs):
        calls.append((keyup.n, set(chosen)))
        return measure(det, keyup, iq, chosen, *args, **kwargs)

    def no_detect(*args, **kwargs):
        pytest.fail("A targeted edit reran detection.")

    monkeypatch.setattr(worker, "detect", no_detect)
    monkeypatch.setattr(worker, "_measure_keyup", watch)

    _edit(scene, 1, 2, "m17")
    first = _row(scene, 2)["analyse_as"]
    assert first["analyser"] == "m17"
    assert load(scene, "m17/k02.json", 2)["values"]["sync"] is False
    assert "2" not in load(scene, "m17.json", 2)["skipped"]
    assert _bytes(rev_dir(scene)) == base
    after = _bytes(rev_dir(scene, 2))
    unchanged = {
        path
        for path in base
        if path.as_posix()
        not in {
            "m17.json",
            "summary.json",
            "meta.json",
            "table.json",
            "tests.json",
        }
    }
    assert all(base[path] == after[path] for path in unchanged)
    assert _row(scene, 2, 1) == _row(scene, 1, 1)

    _edit(scene, 2, 3, "p25")
    assert _row(scene, 3)["analyse_as"] == first | {"analyser": "p25"}
    assert not (rev_dir(scene, 3) / "m17/k02.json").exists()
    assert "2" in load(scene, "m17.json", 3)["skipped"]
    assert load(scene, "p25/k02.json", 3)["values"]["sync"] is False

    _edit(scene, 3, 4, None)
    assert "analyse_as" not in _row(scene, 4) and "keyup_edits" not in _read_record(scene)
    assert not (rev_dir(scene, 4) / "p25/k02.json").exists()
    assert "2" in load(scene, "p25.json", 4)["skipped"]
    assert calls == [(2, {"m17"}), (2, {"m17", "p25"}), (2, {"p25"})]
    assert load(scene, "table.json", 4)["rev"] == load(scene, "tests.json", 4)["rev"] == 4


def test_preferred_decode_keeps_sync_and_analogue_above_the_explicit_diagnostic():
    def found(**values):
        return {"1": {"status": "ok", "values": values}}

    results = {name: {} for name in worker.PER_KEYUP}
    results.update(m17=found(sync=False), p25=found(sync=False))
    assert worker._preferred_decode(results, "1")["mode"] == "m17"
    assert worker._preferred_decode(results, "1", "p25") == {"mode": "p25", "values": {}, "sync": False}
    results["fm"] = found(tone_share=0.9)
    assert worker._preferred_decode(results, "1", "p25")["mode"] == "fm"
    results["nxdn"] = found(sync=True)
    assert worker._preferred_decode(results, "1", "p25")["mode"] == "nxdn"


def test_builtin_failure_removes_partial_artifacts_and_keeps_siblings(scene, monkeypatch):
    first = rev_dir(scene)
    sibling = (first / "m17/k01.json").read_bytes()

    def fail(*args, n, voice_dir, **kwargs):
        assert n == 2
        voice_dir.mkdir(exist_ok=True)
        (voice_dir / "k02-voice.wav").write_bytes(b"partial")
        raise RuntimeError("measurement failed")

    monkeypatch.setattr(m17, "run", fail)
    _edit(scene, 1, 2, "m17")
    result = load(scene, "m17.json", 2)["keyups"]["2"]
    assert result["status"] == "error" and "measurement failed" in result["error"]
    assert load(scene, "summary.json", 2)["errors"] == 1
    assert (rev_dir(scene, 2) / "m17/k01.json").read_bytes() == sibling
    assert not (rev_dir(scene, 2) / "m17/k02-voice.wav").exists()


def test_targeted_levels_and_audio_use_the_original_grid(scene):
    _edit(scene, 1, 2, "levels")
    assert load(scene, "levels.json", 2) == load(scene, "levels.json", 1)
    _edit(scene, 2, 3, "audio")
    assert (rev_dir(scene, 3) / "clips/k02.wav").read_bytes() == (rev_dir(scene, 2) / "clips/k02.wav").read_bytes()


def test_targeted_rerun_replaces_only_the_selected_transmission_artifacts(tmp_path):
    calls = [synthetic.dmr_voice(2, seed=i, src=1000 + i, pad=0.15) for i in range(1, 5)]
    iq = np.concatenate([*calls[:2], synthetic.noise(1.5, sigma=0.7, seed=6), *calls[2:]])
    folder = build_run(tmp_path, iq, manifest={"analysers": {"detector": {"options": {"hang_s": 0.6}}}})
    normal = {"dmr": setting(fake_decoder(tmp_path), 30)}
    loud = {"dmr": setting(fake_decoder(tmp_path, mode="loud"), 30)}
    worker.analyse_run(folder, 1, voice_decoders=normal, export=False)
    original = _bytes(rev_dir(folder) / "dmr")
    for n in (1, 2):
        full = load(folder, f"dmr/k{n:02d}.json")
        assert len(full["voice_map"]["transmissions"]) == 2
        assert full["voice_map"]["voice_timeline_file"] == f"dmr/k{n:02d}-listen.wav"
        assert "voice_map" not in load(folder, "dmr.json")["keyups"][str(n)]

    worker.retest_run(folder, 2, export=False)
    assert _bytes(rev_dir(folder, 2) / "dmr") == original
    worker.analyse_run(folder, 3, only="levels", export=False)
    before = rev_dir(folder, 3) / "dmr"
    assert _bytes(before) == original

    _edit(folder, 3, 4, "dmr", voice_decoders=loud, export=False)
    after = rev_dir(folder, 4) / "dmr"
    updated = _bytes(after)
    assert _bytes(before) == original
    assert updated.keys() == original.keys()
    assert (before / "k02-listen.wav").read_bytes() != (after / "k02-listen.wav").read_bytes()
    sibling = {
        path: data for path, data in original.items() if "k01" in str(path) or path.name in ("1.frames", "1.json")
    }
    assert sibling and all(updated[path] == data for path, data in sibling.items())
    assert (after / "transmissions/k02/over-02/2.frames").is_file()

    _edit(folder, 4, 5, "dmr", export=False)
    rerun = load(folder, "dmr/k02.json", 5)["voice_map"]
    assert "voice_timeline_file" not in rerun
    assert all(over["reason"] == "No DMR voice decoder is configured." for over in rerun["transmissions"])
    target = rev_dir(folder, 5) / "dmr"
    assert all(not (target / f"k02-{name}").exists() for name in ("listen.wav", "voice.wav", "voice.mp3"))
    assert (target / "transmissions/k02/over-02/2.frames").is_file()
    assert all((target / path).read_bytes() == data for path, data in sibling.items())
    assert _bytes(after) == updated


@pytest.mark.parametrize("valid", [True, False])
def test_legacy_geometry_is_recovered_only_for_valid_bounds(scene, valid):
    record = _read_record(scene)
    record["analysis"]["revs"][-1].pop("geometry")
    _record(scene, record)
    if not valid:
        base = load(scene, "summary.json")
        base["keyups"][1]["t0"] += 0.003
        (rev_dir(scene) / "summary.json").write_text(json.dumps(base))
        with pytest.raises(EditError, match="original bounds"):
            _edit(scene, 1, 2, "p25")
        assert not rev_dir(scene, 2).exists()
    else:
        _edit(scene, 1, 2, "p25")
        assert load(scene, "p25/k02.json", 2)["values"]["sync"] is False


def test_full_analysis_reconnects_shifted_choice_and_clear_uses_original_anchor(scene, monkeypatch):
    _edit(scene, 1, 2, "p25")
    choice = _row(scene, 2)["analyse_as"]
    detect = worker.detect

    def shift(*args, **kwargs):
        det = detect(*args, **kwargs)
        old = det.keyups[1]
        moved = window_keyup(2, old.segment, old.w0 + 1, old.w1, det.segments, det.sample_rate)
        return replace(det, keyups=[det.keyups[0], moved])

    monkeypatch.setattr(worker, "detect", shift)
    worker.analyse_run(scene, 3, only="fsk4")  # Same count, different bounds, so even P25 must rerun.
    row = _row(scene, 3)
    assert row["analyse_as"] == choice
    assert row["identity"] != choice["identity"]
    assert load(scene, "p25/k02.json", 3)["values"]["sync"] is False
    assert load(scene, "spectra/k02.json", 3) != load(scene, "spectra/k02.json", 2)
    _edit(scene, 3, 4, None)
    assert "keyup_edits" not in _read_record(scene)


def test_full_worker_accepts_manual_edits_and_routes_the_manual_row_through_analysers(tmp_path):
    iq = synthetic.tone_burst(1.0, 0.5, 300, 2_500, 1_000, seed=3)
    folder = build_run(tmp_path, iq)
    worker.analyse_run(folder, 1)
    det = worker.detect(folder / "iq.u8", 240_000, 50_000)
    grid = CaptureGrid.from_detection(det)
    edits, saved = KeyupEdits().mark(grid, 0.10, 0.30)
    edits = edits.choose(saved.identity, "p25")
    worker.analyse_run(folder, 2, base_rev=1, edits=edits)
    row = _row(folder, 2)
    assert row["manual"] == saved.id and row["analyse_as"]["identity"] == saved.identity.model_dump()
    assert load(folder, "p25/k02.json", 2)["values"]["sync"] is False
    assert [row["n"] for row in load(folder, "summary.json", 2)["keyups"]] == [2, 1]
    assert KeyupEdits.from_record(_read_record(folder)) == edits


def test_pinned_stage_checks_revision_and_keeps_record_and_exports_until_publication(scene, capsys):
    record = _read_record(scene)
    original = _bytes(rev_dir(scene))
    exports = _bytes(scene / "export")
    with pytest.raises(EditError, match="results changed"):
        _edit(scene, 5, 2, "p25")
    block = _edit(scene, 1, 2, "p25", point=False)
    assert _read_record(scene) == record and _bytes(scene / "export") == exports
    assert _bytes(rev_dir(scene)) == original
    done = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert block == done["analysis"] and done["keyup_edits"]["choices"][0]["analyser"] == "p25"
    assert rev_dir(scene, 2).is_dir()


def test_plugin_edit_keeps_sibling_results_images_provenance_and_capture_scope(tmp_path, monkeypatch):
    project = make_project(tmp_path / "project", {"ok_all": {}, "capture_scope": {}})
    folder = build_run(tmp_path, lab_capture("ideal"))
    with_project(folder, project)
    worker.analyse_run(folder, 1)
    original = _bytes(rev_dir(folder))
    original_light = load(folder, "plugins/ok_all.json")["keyups"]["1"]
    code = project / "analysers/ok_all.py"
    code.write_text(code.read_text().replace('VERSION = "1.0.0"', 'VERSION = "1.0.1"'))
    dispatch = worker.plugins.run_plugin

    def only_target(block, run_dir, rev_dir, keyups, *args, **kwargs):
        assert block.name == "ok_all"
        assert [key["n"] for key in keyups] == [2]
        return dispatch(block, run_dir, rev_dir, keyups, *args, **kwargs)

    monkeypatch.setattr(worker.plugins, "run_plugin", only_target)
    with pytest.raises(EditError, match="unavailable"):
        _edit(folder, 1, 2, "capture_scope")
    _edit(folder, 1, 2, "ok_all")
    data = load(folder, "plugins/ok_all.json", 2)["keyups"]
    assert data["1"] == original_light
    assert data["2"]["version"] == "1.0.1" and data["2"]["rev"] == 2
    current = _bytes(rev_dir(folder, 2))
    keeps = ("plugins/capture_scope", "plugins/ok_all/k01", "logs/capture_scope.log")
    assert all(current[path] == value for path, value in original.items() if path.as_posix().startswith(keeps))
    assert _bytes(rev_dir(folder)) == original

    code.write_text(
        code.read_text().replace(
            '    (ctx.out_dir / "plot.png")',
            '    raise RuntimeError("bad measurement")\n    (ctx.out_dir / "plot.png")',
        )
    )
    _edit(folder, 2, 3, None)
    result = load(folder, "plugins/ok_all.json", 3)["keyups"]
    assert result["1"] == original_light and result["2"]["status"] == "error"
    assert not (rev_dir(folder, 3) / "plugins/ok_all/k02").exists()
    assert not (rev_dir(folder, 3) / "plugins/ok_all/k02.json").exists()
    summary = load(folder, "summary.json", 3)
    assert summary["errors"] == 1 and summary["plugins"]["ok_all"]["errors"] == 1


def test_targeted_fm_detect_uses_carried_digital_sync(tmp_path):
    tone = synthetic.tone_burst(1.0, 0.5, 300, 2_500, 1_000, seed=3)
    folder = build_run(tmp_path, np.concatenate([tone, lab_capture("ideal")]))
    worker.analyse_run(folder, 1)
    original = load(folder, "fm.json")["skipped"]["2"]
    assert "M17 frame sync" in original
    _edit(folder, 1, 2, "fm")
    assert load(folder, "fm.json", 2)["keyups"]["2"]["status"] == "ok"
    assert (rev_dir(folder, 2) / "fm/k02-voice.wav").is_file()
    _edit(folder, 2, 3, None)
    assert load(folder, "fm.json", 3)["skipped"]["2"] == original
    assert not (rev_dir(folder, 3) / "fm/k02-voice.wav").exists()


def test_changed_pin_after_measurement_discards_staging_and_leaves_exports_untouched(scene, monkeypatch):
    from shutil import copytree

    copytree(rev_dir(scene, 1), rev_dir(scene, 2))
    exports = _bytes(scene / "export")
    measure = worker._measure_keyup

    def move_pin(*args, **kwargs):
        made = measure(*args, **kwargs)
        record = _read_record(scene)
        record["analysis"]["current_rev"] = 2
        _record(scene, record)
        return made

    monkeypatch.setattr(worker, "_measure_keyup", move_pin)
    with pytest.raises(EditError, match="results changed"):
        _edit(scene, 1, 3, "p25")
    assert not (scene / "analysis/.rev-3.tmp").exists() and not rev_dir(scene, 3).exists()
    assert _read_record(scene)["analysis"]["current_rev"] == 2
    assert "keyup_edits" not in _read_record(scene) and _bytes(scene / "export") == exports


def _real_result(tmp_path, analyser, iq):
    """What the P25 or NXDN analyser itself emits for the first key-up in `iq` (no hand-built `sync`)."""
    path = tmp_path / "iq.u8"
    np.asarray(iq, np.uint8).tofile(path)
    det = detect(path, 240_000, 50_000.0, threshold_db=10.0)
    return analyser.run(keyup_audio.load(det, det.keyups[0], path))


def test_preferred_eye_precedence_is_m17_dmr_p25_nxdn_then_fsk4(tmp_path):
    def result(**values):
        return {"1": {"status": "ok", "values": values}}

    p25_result = _real_result(tmp_path, p25_analyser, synthetic.p25_voice(2))
    nxdn_result = _real_result(tmp_path, nxdn_analyser, synthetic.nxdn_voice(2))
    # The analysers leave `sync` unset on success: the shape the worker must cope with.
    assert "sync" not in p25_result["values"] and p25_result["values"]["p25_frames"] > 0
    assert "sync" not in nxdn_result["values"] and nxdn_result["values"]["nxdn_frames"] > 0
    figures = {"outer_hz": 1800.0, "inner_hz": 600.0, "ratio": 0.333, "eye_open": 0.9, "eye_snr_db": 20.0}
    results = {name: {} for name in worker.PER_KEYUP}
    results["fsk4"] = result(mode="4fsk", **{**figures, "outer_hz": 1.0})
    assert worker._preferred_eye(results, "1")["outer_hz"] == 1.0
    results["nxdn"] = {"1": nxdn_result}
    eye = worker._preferred_eye(results, "1")
    assert (eye["outer_hz"], eye["mode"], eye["eye_mode"]) == (nxdn_result["values"]["outer_hz"], "4fsk", "nxdn")
    results["p25"] = {"1": p25_result}
    eye = worker._preferred_eye(results, "1")
    assert (eye["outer_hz"], eye["eye_mode"]) == (p25_result["values"]["outer_hz"], "p25")
    results["dmr"] = result(dmr_sync_found=True, mode="4fsk", **{**figures, "outer_hz": 1944.0})
    assert worker._preferred_eye(results, "1")["outer_hz"] == 1944.0
    results["m17"] = result(m17_sync_found=True, mode="4fsk", **{**figures, "outer_hz": 2400.0})
    assert worker._preferred_eye(results, "1")["outer_hz"] == 2400.0


def test_preferred_eye_ignores_unsynced_or_figureless_p25_and_nxdn(tmp_path):
    def result(**values):
        return {"1": {"status": "ok", "values": values}}

    results = {name: {} for name in worker.PER_KEYUP}
    results["fsk4"] = result(mode="4fsk", outer_hz=1.0)
    real = _real_result(tmp_path, p25_analyser, synthetic.p25_voice(2))
    # No frames and an explicit `sync=False`, as the analyser reports a signal with no P25 frame sync.
    results["p25"] = {"1": {**real, "values": {**real["values"], "sync": False, "p25_frames": 0}}}
    results["nxdn"] = result(nxdn_frames=3)  # frames but no eye figures
    assert worker._preferred_eye(results, "1")["outer_hz"] == 1.0
    results["nxdn"] = result(outer_hz=1050.0, nxdn_frames=0)  # figures but no frames
    assert worker._preferred_eye(results, "1")["outer_hz"] == 1.0


def test_batch_switches_and_clears_together_or_leaves_the_base_intact(scene):
    def batch(first, second):
        edit = worker.KeyupChoiceJob(
            base_rev=2,
            changes=(
                worker.KeyupChange(number=1, analyser=first),
                worker.KeyupChange(number=2, analyser=second),
            ),
        )
        worker.analyse_keyups(scene, 3, edit=edit)

    _edit(scene, 1, 2, "p25")
    before = _bytes(rev_dir(scene, 2))
    record = _read_record(scene)
    with pytest.raises(EditError, match="unavailable"):
        batch("fm", "missing")
    assert not rev_dir(scene, 3).exists() and record == _read_record(scene)
    assert _bytes(rev_dir(scene, 2)) == before
    batch("fm", None)
    assert _row(scene, 3, 1)["analyse_as"]["analyser"] == "fm"
    assert "analyse_as" not in _row(scene, 3, 2)
    assert "1" in load(scene, "fm.json", 3)["keyups"]
    assert "2" in load(scene, "p25.json", 3)["skipped"]
    assert _bytes(rev_dir(scene, 2)) == before
    assert len(KeyupEdits.from_record(_read_record(scene)).choices) == 1
