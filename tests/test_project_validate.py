import os

import pytest

from tests.project_helpers import BROKEN, DM32, UV5R, copy_project, edit_json, edit_manifest
from workbench.project import validate_project

GAIN_ZERO = "gain 0 is automatic gain, not 0 dB; the profiling captures clipped 21–27 % of samples this way"


def test_am_and_ssb_project_options_and_thresholds(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest.update(
            analysers={
                **manifest["analysers"],
                "am": {"options": {"audio_bw_hz": 1800}},
                "ssb": {"enabled": False, "options": {"audio_bw_hz": 4500, "sideband": "lsb"}},
            },
            tests=[
                {"id": "am-depth", "kind": "threshold", "pass": "am.over_modulation == false"},
                {"id": "ssb-sideband", "kind": "threshold", "pass": 'ssb.sideband == "lsb"'},
            ],
        ),
    )
    report = validate_project(folder)
    assert report.errors == []
    assert [warning.where for warning in report.warnings] == ["project.json: analysers.ssb"]


def test_mode_warning_requires_a_written_legacy_enabled_field(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            m17={},
            dmr={"enabled": True},
            nxdn={"enabled": False, "mode": "expect"},
            p25={"mode": "off"},
        ),
    )
    report = validate_project(folder)
    assert not report.errors
    assert [warning.where for warning in report.warnings] == [
        "project.json: analysers.dmr",
        "project.json: analysers.nxdn",
    ]
    assert all("Remove `enabled`" in warning.fix for warning in report.warnings)


def test_bad_am_and_ssb_options_name_the_fields_to_fix(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            am={"options": {"audio_bw_hz": True, "sideband": "lsb"}},
            ssb={"options": {"audio_bw_hz": 4501, "sideband": "LSB", "voice_dir": "somewhere"}},
        ),
    )
    report = validate_project(folder)
    assert {item.where: item.message for item in report.errors} == {
        "project.json: analysers.am.options.audio_bw_hz": "AM audio bandwidth must be a number from 1800 through 4500 Hz.",
        "project.json: analysers.am.options.sideband": "`am` has no option 'sideband'",
        "project.json: analysers.ssb.options.audio_bw_hz": "SSB audio bandwidth must be a number from 1800 through 4500 Hz.",
        "project.json: analysers.ssb.options.sideband": "SSB sideband must be auto, usb or lsb.",
        "project.json: analysers.ssb.options.voice_dir": "`ssb` has no option 'voice_dir'",
    }


def test_uv5r_example_validates_clean():
    report = validate_project(UV5R)
    assert report.ok and report.errors == [] and report.warnings == []


def test_dm32_example_has_only_the_gain_warning_because_its_run_scope_tests_read_run_level_values():
    report = validate_project(DM32)
    assert report.ok and report.errors == []
    (gain,) = report.warnings
    assert gain.where == "project.json: dongle.gain_db"
    assert "Gain is automatic" in gain.message and gain.fix


def test_a_run_scope_threshold_reading_an_analyser_is_warned_about_and_a_keyup_threshold_is_not(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda m: m.update(
            tests=[
                {"id": "a", "kind": "threshold", "applies": {"scope": "run"}, "pass": "levels.level_db > 0"},
                {"id": "b", "kind": "threshold", "applies": {"scope": "keyup"}, "pass": "levels.level_db > 0"},
                {"id": "c", "kind": "threshold", "pass": "levels.level_db > 0"},
            ]
        ),
    )
    report = validate_project(folder)
    assert report.errors == []
    assert [item.where for item in report.warnings] == ["project.json: tests[0].applies.scope"]


def test_built_in_default_project_validates_clean():
    from workbench.project import builtin_projects

    default = next(item for item in builtin_projects() if item.id == "default")
    assert validate_project(default.dir).warnings == [] and validate_project(default.dir).ok


def test_gain_zero_reads_as_auto_and_warns(tmp_path):
    folder = copy_project(DM32, tmp_path / "p")
    edit_manifest(folder, lambda m: m["dongle"].update(gain_db=0))
    report = validate_project(folder)
    assert report.ok
    assert next(item.message for item in report.warnings) == GAIN_ZERO


# Every kind of problem the broken example holds: (where, a piece of the message).
BROKEN_ERRORS = [
    ("timelines/bad.json: steps[0].prompt.cue_s", "Extra inputs are not permitted"),
    ("timelines/bad.json: steps[1]", "'juggle'"),
    ("timelines/bad.json: steps[2].action", "needs 'cue_s'"),
    ("timelines/bad.json: steps[3].timer.seconds", "greater than or equal to 1"),
    ("timelines/bad.json: steps[4].input.fields[0]", "'options'"),
    ("project.json: frequencies", "share the id 'main'"),
    ("project.json: frequencies[1].hz", "outside what the dongle can tune"),
    ("project.json: dongle.ppm", "500 ppm"),
    ("project.json: dongle.sample_rate", "500000 S/s"),
    ("project.json: tags.bandwidth", "numeric Hz values only"),
    ("project.json: tags.run_dir", "is a placeholder name"),
    ("project.json: markers", "share the key '1'"),
    ("project.json: markers[0].tags.radio", "'C' is not a declared value"),
    ("project.json: decode_profiles[0]", "nope@3 was not found"),
    ("analysers/no_sidecar.py", "no sidecar"),
    ("project.json: analysers.ghost", "neither a built-in nor a file"),
    ("project.json: analysers.levels.options.silent_rms_hz", "positive number"),
    ("project.json: analysers.levels.options.loudness", "no option"),
    ("project.json: tests", "share the id 'dup'"),
    ("project.json: tests[1].applies.tags.radio", "'Z' is not a declared value"),
    ("project.json: tests[1].applies.markers", "No marker is labelled 'Nothing'"),
    ("project.json: tests[1].file", "tests/missing.py does not exist"),
    ("project.json: tests[1].file", "tests/missing.md is missing"),
    ("project.json: tests[2].file", "tests/lonely.md is missing"),
    ("project.json: results_table.group_by", "Tag 'nope' is not declared"),
    ("project.json: results_table.columns", "'bogus' is not a built-in column"),
    ("project.json: results_table.columns", "'sent' is a built-in column name"),
    ("project.json: results_table.columns[2].count", "Expected one of =="),
    ("project.json: actions.missing-exe.argv[0]", "not an executable file"),
    ("project.json: actions.not-exec.argv[0]", "not an executable file"),
    ("project.json: actions.not-on-path.argv[0]", "not on PATH"),
    ("project.json: actions.elsewhere.argv[1]", "Unknown placeholder {nonsense}"),
    ("project.json: actions.elsewhere.results.path", "not under {run_dir}"),
    ("project.json: actions.elsewhere.cwd", "not a folder"),
    ("timelines/main.json: frequency", "No frequency has the id 'elsewhere'"),
    ("timelines/main.json: steps", "share the id 'a'"),
    ("timelines/main.json: recording.to", "No step has the id 'nowhere'"),
    ("timelines/main.json: steps[0] (a).text", "Unknown placeholder {mystery}"),
    ("timelines/main.json: steps[1] (a).tags.radio", "'C' is not a declared value"),
    ("timelines/main.json: steps[1] (a).tags.colour", "Tag 'colour' is not declared"),
    ("timelines/main.json: steps[2] (c).action", "needs an action of kind 'check'"),
    ("timelines/main.json: steps[3] (d).action", "needs an action of kind 'action'"),
    ("timelines/main.json: steps[4] (e).action", "No action has the id 'absent'"),
    ("timelines/main.json: steps[5] (f).analysers", "'phantom'"),
    ("timelines/main.json: steps[5] (f).tests", "No test has the id 'absent-test'"),
]
BROKEN_WARNINGS = [
    ("project.json: workbench", "opens read-only"),
    ("project.json: dongle.gain_db", GAIN_ZERO),
    ("analysers/no_sidecar.py", "no VERSION"),
    ("project.json: analysers.levels", "always run"),
    ("project.json: actions.shelled.argv[0]", "runs a command string"),
]


def _present(items, where, text):
    return any(item.where == where and text in item.message for item in items)


def test_broken_example_lists_every_error_with_a_fix():
    report = validate_project(BROKEN)
    assert not report.ok
    for where, text in BROKEN_ERRORS:
        assert _present(report.errors, where, text), (where, text)
    for where, text in BROKEN_WARNINGS:
        assert _present(report.warnings, where, text), (where, text)
    assert len(report.errors) == len(BROKEN_ERRORS) and len(report.warnings) == len(BROKEN_WARNINGS)
    for item in [*report.errors, *report.warnings]:
        assert item.where and item.message and item.fix


def test_report_shape():
    body = validate_project(BROKEN).as_dict()
    assert set(body) == {"ok", "errors", "warnings"} and body["ok"] is False
    assert set(body["errors"][0]) == {"where", "message", "fix"}


# One change to a clean project, and the one thing it must report: (project, change, where, message piece).
def _manifest(change):
    return lambda folder: edit_manifest(folder, change)


CASES = {
    "unknown key": (UV5R, _manifest(lambda m: m.update(colour=1)), "project.json: colour", "Extra inputs"),
    "schema 2": (UV5R, _manifest(lambda m: m.update(schema=2)), "project.json: schema", "Input should be 1"),
    "bad id": (UV5R, _manifest(lambda m: m.update(id="A B")), "project.json: id", "must be a slug"),
    "bad range": (
        UV5R,
        _manifest(lambda m: m.update(workbench="soon")),
        "project.json: workbench",
        "not a version range",
    ),
    "gain too high": (DM32, _manifest(lambda m: m["dongle"].update(gain_db=99)), "dongle.gain_db", "outside 0 to 50"),
    "env name": (
        DM32,
        _manifest(lambda m: m["actions"]["send6"].update(env=["lab_src"])),
        "project.json: actions.send6.env[0]",
        "must be UPPER_SNAKE_CASE",
    ),
    "timeline from": (
        DM32,
        lambda folder: edit_json(folder / "timelines/rxa.json", lambda t: t["recording"].update({"from": "nope"})),
        "recording.from",
        "No step has the id 'nope'",
    ),
    "timeline file missing": (
        DM32,
        lambda folder: (folder / "timelines/rxa.json").unlink(),
        "timelines/rxa.json",
        "File not found",
    ),
    "timeline file not json": (
        DM32,
        lambda folder: (folder / "timelines/rxa.json").write_text("{"),
        "timelines/rxa.json",
        "Not valid JSON",
    ),
    "project not json": (
        DM32,
        lambda folder: (folder / "project.json").write_text("[1,"),
        "project.json",
        "Not valid JSON",
    ),
    "decode profile": (
        UV5R,
        lambda folder: (folder / "decode-profiles/bk4819-2fsk@2.json").unlink(),
        "decode_profiles[0]",
        "bk4819-2fsk@2 was not found",
    ),
    "invalid project profile": (
        UV5R,
        lambda folder: (folder / "decode-profiles/bk4819-2fsk@2.json").write_text("{}"),
        "decode-profiles/bk4819-2fsk@2.json",
        "missing",
    ),
    "sidecar missing": (
        UV5R,
        lambda folder: (folder / "analysers/fsk_frame_timing.md").unlink(),
        "analysers/fsk_frame_timing.py",
        "no sidecar",
    ),
    "python test file missing": (
        UV5R,
        lambda folder: (folder / "tests/seq_increments.py").unlink(),
        "tests[3].file",
        "does not exist",
    ),
    "python test outside": (
        UV5R,
        _manifest(lambda m: m["tests"][3].update(file="../../outside.py")),
        "tests[3].file",
        "outside the project folder",
    ),
    "timeline outside": (
        UV5R,
        _manifest(lambda m: m["timelines"].update(bench2="../x.json")),
        "timelines.bench2",
        "outside the project folder",
    ),
    "bandwidth pattern": (
        UV5R,
        _manifest(lambda m: m["tags"].update(bandwidth={"pattern": "[0-9]+"})),
        "tags.bandwidth",
        "numeric Hz values only",
    ),
    "marker tag": (
        UV5R,
        _manifest(lambda m: m["markers"][0].update(tags={"kind": "chatter"})),
        "markers[0].tags.kind",
        "chatter",
    ),
    "results path": (
        DM32,
        _manifest(lambda m: m["actions"]["rx-chain"]["results"].update(path="{run_dir}/../x.json")),
        "results.path",
        "not under {run_dir}",
    ),
    "results column": (
        UV5R,
        _manifest(lambda m: m["results_table"]["columns"].append("rx_good")),
        "results_table.columns",
        "not a built-in column",
    ),
    "count expression": (
        UV5R,
        _manifest(lambda m: m["results_table"]["columns"].append({"id": "x", "label": "X", "count": "input.rx =="})),
        "results_table.columns[7].count",
        "ends too soon",
    ),
    "count reads an undeclared tag": (
        UV5R,
        _manifest(lambda m: m["results_table"]["columns"].append({"id": "x", "label": "X", "count": "tags.nope == 1"})),
        "results_table.columns[7].count",
        "Tag 'nope' is not declared",
    ),
    "bash -c": (
        DM32,
        _manifest(lambda m: m["actions"]["send6"].update(argv=["bash", "-c", "true"])),
        "actions.send6.argv[0]",
        "command string",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_each_problem_is_reported_with_a_fix(name, tmp_path):
    source, change, where, text = CASES[name]
    folder = copy_project(source, tmp_path / "p")
    change(folder)
    report = validate_project(folder)
    found = [item for item in [*report.errors, *report.warnings] if where in item.where and text in item.message]
    assert found, (name, report.as_dict())
    assert all(item.fix for item in found)
    assert report.ok == (name == "bash -c")  # the shell case is a warning, every other case an error


def test_argv0_is_resolved_with_tilde_and_against_cwd(tmp_path, monkeypatch):
    folder = copy_project(DM32, tmp_path / "p")
    tools = folder / "bin"
    tools.mkdir()
    script = tools / "run.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    home = tmp_path / "home"
    (home / "tools").mkdir(parents=True)
    (home / "tools" / "go").write_text("#!/bin/sh\n")
    (home / "tools" / "go").chmod(0o755)
    monkeypatch.setenv("HOME", str(home))

    def action(argv, cwd=None):
        edit_manifest(
            folder,
            lambda m: m["actions"].update(probe={"kind": "action", "argv": argv, **({"cwd": cwd} if cwd else {})}),
        )
        return [item for item in validate_project(folder).errors if "actions.probe" in item.where]

    assert action(["./run.sh"], "bin") == []  # relative to cwd, which is relative to the project
    assert action(["bin/run.sh"]) == []  # no cwd: the project folder
    assert action(["~/tools/go"]) == []  # ~ is the home folder
    assert action(["{project_dir}/bin/run.sh"]) == []
    assert action(["./gone.sh"], "bin")
    assert action(["~/tools/missing"])
    assert action(["/definitely/not/here"])
    assert action(["python3"]) == []  # a bare name on PATH
    assert action(["{run_dir}/made-by-an-earlier-step"]) == []  # only known when the action runs
    os.chmod(script, 0o644)
    assert action(["./run.sh"], "bin")  # exists but is not executable


def test_placeholders_and_literal_braces(tmp_path):
    folder = copy_project(DM32, tmp_path / "p")
    edit_json(
        folder / "timelines/rxa.json",
        lambda t: t["steps"][3].update(text="Pick {variant} for {firmware} in {run_dir}, {{not a name}}"),
    )
    assert validate_project(folder).errors == []
    edit_json(folder / "timelines/rxa.json", lambda t: t["steps"][3].update(text="Pick {varient}"))
    [problem] = validate_project(folder).errors
    assert "Unknown placeholder {varient}" in problem.message and "{variant}" in problem.fix


def test_a_project_for_another_workbench_version_is_a_warning(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda m: m.update(workbench=">=0.5"))
    report = validate_project(folder, version="0.1.0")
    assert report.ok
    assert any("made for workbench >=0.5, this is 0.1.0" in item.message for item in report.warnings)
    assert validate_project(folder, version="0.6.0").warnings == []


def test_shared_decode_profiles_resolve_from_the_data_dir(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    shared = tmp_path / "data" / "decode-profiles"
    shared.mkdir(parents=True)
    profile = (folder / "decode-profiles/bk4819-2fsk@2.json").read_text()
    (folder / "decode-profiles/bk4819-2fsk@2.json").rename(shared / "bk4819-2fsk@2.json")
    (shared / "bk4819-2fsk@2.json").write_text(profile)
    assert validate_project(folder, data_dir=tmp_path / "data").ok
    assert not validate_project(folder, data_dir=tmp_path / "empty").ok


def _change_test(tmp_path, change):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, change)
    return validate_project(folder)


def test_threshold_expressions_are_parsed_and_a_syntax_error_shows_a_caret(tmp_path):
    report = _change_test(tmp_path, lambda m: m["tests"][1].update({"pass": "abs(levels.offset_hz) <"}))
    [error] = report.errors
    assert error.where == "project.json: tests[1].pass"
    assert "ends too soon" in error.message and error.message.splitlines()[-1].strip() == "^" and error.fix
    warn = _change_test(tmp_path / "w", lambda m: m["tests"][0].update({"warn": "levels.rms_dev_audio_hz >>> 10"}))
    assert [e.where for e in warn.errors] == ["project.json: tests[0].warn"]


def test_threshold_refs_must_name_known_analysers_declared_tags_and_declared_input_fields(tmp_path):
    def change(m):
        m["tests"][1]["pass"] = "levl.offset_hz > 1 and tags.nope == 1 and input.bogus == 1 and tags.rate == 450"
        m["tests"][0]["pass"] = 'input.rx == "Good" and fsk_frame_timing.ok == true and tags.rate == 450'

    report = _change_test(tmp_path, change)
    messages = [(e.where, e.message) for e in report.errors]
    assert len(messages) == 3
    assert any("'levl' is not a built-in analyser" in m for _, m in messages)
    assert any("Tag 'nope' is not declared" in m for _, m in messages)
    assert any("'bogus'" in m and "input step" in m for _, m in messages)  # `input.rx` is asked for by bench2


def test_python_test_files_need_check_version_known_scope_and_analysers(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "tests" / "seq_increments.py").write_text('NEEDS = ["fsk9"]\nSCOPE = "capture"\n', encoding="utf-8")
    messages = [e.message for e in validate_project(folder).errors]
    assert any("no check(keyup, run) function" in m for m in messages)
    assert any("no VERSION" in m for m in messages)
    assert any("SCOPE must be" in m for m in messages)
    assert any("NEEDS names 'fsk9'" in m for m in messages)
    (folder / "tests" / "seq_increments.py").write_text("def check(:\n", encoding="utf-8")
    assert any("not valid Python" in e.message for e in validate_project(folder).errors)


def _with_screen_log(folder, screen, presets=None):
    edit_manifest(folder, lambda m: m.update(screens=presets or {}))
    step = {
        "id": "photo",
        "block": "input",
        "text": "Photograph the log",
        "bind": "run",
        "fields": [{"name": "log", "type": "screen-log", "screen": screen}],
    }
    edit_json(folder / "timelines/bench2.json", lambda t: t["steps"].append(step))


def test_a_screen_log_field_naming_a_built_in_preset_is_fine(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    _with_screen_log(folder, "d890-list@1")
    assert validate_project(folder).ok


def test_an_unknown_screen_preset_is_an_error_with_a_fix(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    _with_screen_log(folder, "d890-list@9")
    report = validate_project(folder)
    found = [e for e in report.errors if e.where.endswith("(photo).fields.log.screen")]
    assert found and "d890-list@9" in found[0].message and "d890-list@1" in found[0].fix and "screens" in found[0].fix


def test_a_project_preset_with_a_box_outside_its_size_is_an_error(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    bad = {"label": "P", "size": [10, 10], "regions": [{"name": "rows", "box": [0, 0, 20, 5]}]}
    _with_screen_log(folder, "mine", {"mine": bad})
    report = validate_project(folder)
    assert [e.where for e in report.errors] == ["project.json: screens.mine"]
    assert "outside the 10x10 screen" in report.errors[0].message and report.errors[0].fix


def test_a_sample_row_longer_than_max_chars_is_a_warning_not_an_error(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    long = {
        "label": "P",
        "size": [100, 80],
        "regions": [{"name": "rows", "box": [0, 10, 100, 60]}],
        "rows": {"count": 3, "pitch": 20, "first_y": 10, "max_chars": 5},
        "sample": [[1, "much too long"]],
    }
    _with_screen_log(folder, "mine", {"mine": long})
    report = validate_project(folder)
    assert report.ok
    assert [w.where for w in report.warnings if "screens" in w.where] == ["project.json: screens.mine.sample"]


@pytest.mark.parametrize(
    "options, invalid",
    [
        ({"sf": 11, "bw_hz": 250_000}, set()),
        ({"sf": "auto", "bw_hz": "auto"}, set()),
        ({"sf": 6, "bw_hz": 12_500, "coding_rate": 4}, {"sf", "bw_hz", "coding_rate"}),
        ({"sf": "8", "bw_hz": 250_000.0}, {"sf", "bw_hz"}),
    ],
)
def test_lora_choices_are_validated(tmp_path, options, invalid):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda manifest: manifest["analysers"].update(lora={"mode": "detect", "options": options}))
    report = validate_project(folder)
    assert {item.where for item in report.errors} == {f"project.json: analysers.lora.options.{key}" for key in invalid}
    assert all(item.fix for item in report.errors)


@pytest.mark.parametrize("name", ["meshtastic", "meshcore"])
def test_mesh_decrypt_choices_are_validated(tmp_path, name):
    folder = copy_project(UV5R, tmp_path / "p")
    for decrypt, errors in (("public", set()), ("off", set()), ("private", {"decrypt"})):
        edit_manifest(
            folder,
            lambda manifest, decrypt=decrypt: manifest["analysers"].update(
                {name: {"mode": "detect", "options": {"decrypt": decrypt}}}
            ),
        )
        assert {item.where for item in validate_project(folder).errors} == {
            f"project.json: analysers.{name}.options.{key}" for key in errors
        }


@pytest.mark.parametrize(
    "hashtags,valid", [(["#scotland"], True), (["scotland"], False), ("#scotland", False), (["#"], False)]
)
def test_meshcore_hashtags_are_validated(tmp_path, hashtags, valid):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda manifest: manifest["analysers"].update(meshcore={"options": {"hashtags": hashtags}}))
    errors = [item for item in validate_project(folder).errors if item.where.endswith("meshcore.options.hashtags")]
    assert bool(errors) is not valid


@pytest.mark.parametrize(
    ("hz", "errors", "warnings"), [(7_150_000, 0, 1), (24_500_000, 0, 0), (400_000, 1, 0), (1_800_000_000, 1, 0)]
)
def test_hf_project_frequency(tmp_path, hz, errors, warnings):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda manifest: manifest["frequencies"][0].update(hz=hz))
    report = validate_project(folder)
    assert len(report.errors) == errors
    assert len(report.warnings) == warnings
    if warnings:
        assert report.warnings[0].where == "project.json: frequencies[0].hz"
        assert "built-in upconverter" in report.warnings[0].message
        assert "noise" in report.warnings[0].message
    if errors:
        assert "between 500 kHz and 1.7 GHz" in report.errors[0].message


@pytest.mark.parametrize("options", [{"hang_s": 0.06, "whole_capture": False}, {"hang_s": 10, "whole_capture": True}])
def test_detector_options_validate(tmp_path, options):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda manifest: manifest["analysers"].update(detector={"options": options}))
    assert not validate_project(folder).errors


@pytest.mark.parametrize(
    "options", [{"hang_s": True}, {"hang_s": 0.059}, {"hang_s": 10.01}, {"whole_capture": 1}, {"unknown": 1}]
)
def test_bad_detector_options_are_rejected(tmp_path, options):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda manifest: manifest["analysers"].update(detector={"options": options}))
    assert validate_project(folder).errors


@pytest.mark.parametrize("limit", [0.9, 120.1, True, "30", None])
def test_invalid_digital_analysis_limits(tmp_path, limit):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            {name: {"options": {"max_analysed_s": limit}} for name in ("m17", "dmr", "nxdn", "dpmr", "p25")}
        ),
    )
    report = validate_project(folder)
    assert {error.where for error in report.errors} == {
        f"project.json: analysers.{name}.options.max_analysed_s" for name in ("m17", "dmr", "nxdn", "dpmr", "p25")
    }
    assert {error.message for error in report.errors} == {"max_analysed_s must be a number from 1 to 120 seconds"}


def test_digital_analysis_timeout_warning_is_advisory(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(
        folder,
        lambda manifest: manifest["analysers"].update(
            m17={"options": {"max_analysed_s": 120}},
            dmr={"options": {"max_analysed_s": 1}, "timeout_s": 2},
            nxdn={"options": {"max_analysed_s": 30}, "timeout_s": 30},
            p25={"timeout_s": 9},
        ),
    )
    report = validate_project(folder)
    assert not report.errors
    assert {warning.where: warning.message for warning in report.warnings} == {
        "project.json: analysers.nxdn.options.max_analysed_s": (
            "max_analysed_s is 30 s and timeout_s is 30 s. This built-in analyser has no per-analyser timeout."
        ),
        "project.json: analysers.p25.options.max_analysed_s": (
            "max_analysed_s is 10 s and timeout_s is 9 s. This built-in analyser has no per-analyser timeout."
        ),
    }


def test_advance_after_s_without_auto_advance_is_a_warning(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    unused = {"id": "send", "block": "prompt", "text": "Send", "expect": {"keyups": 1}, "advance_after_s": 3}
    used = {**unused, "id": "send2", "auto_advance": True}
    edit_json(folder / "timelines/bench2.json", lambda t: t["steps"].extend([unused, used]))
    report = validate_project(folder)
    assert report.ok
    found = [w for w in report.warnings if "advance_after_s" in w.where]
    assert len(found) == 1 and found[0].where.endswith("(send).advance_after_s") and "auto_advance" in found[0].fix


def test_an_auto_advance_prompt_outside_the_recording_window_is_a_warning(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")

    def change(timeline):
        send = {"block": "prompt", "text": "Send", "expect": {"keyups": 1}, "auto_advance": True}
        steps = timeline["steps"]
        steps.insert(0, {**send, "id": "early"})  # before recording.from
        steps.insert(2, {**send, "id": "inside"})
        steps.insert(4, {**send, "id": "closing"})  # the `to` step with no stop_after_s: recording stops as it opens
        steps.append({**send, "id": "late"})  # after recording.to
        timeline["recording"] = {"from": "ra", "to": "closing"}

    edit_json(folder / "timelines/bench2.json", change)
    report = validate_project(folder)
    assert report.ok
    found = sorted(w.where.split("(")[1].split(")")[0] for w in report.warnings if w.where.endswith(".auto_advance"))
    assert found == ["closing", "early", "late"]


def test_an_auto_advance_prompt_on_the_to_step_with_stop_after_s_is_inside(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")

    def change(timeline):
        timeline["steps"].append(
            {"id": "last", "block": "prompt", "text": "Send", "expect": {"keyups": 1}, "auto_advance": True}
        )
        timeline["recording"] = {"from": "start", "to": "last", "stop_after_s": 5}

    edit_json(folder / "timelines/bench2.json", change)
    assert not [w for w in validate_project(folder).warnings if w.where.endswith(".auto_advance")]
