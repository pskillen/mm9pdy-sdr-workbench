import hashlib

import pytest
from pydantic import ValidationError

from tests.project_helpers import DM32, UV5R, copy_project, edit_manifest
from workbench.project import ProjectError, builtin_projects, compatibility, current_hash, load_project, snapshot
from workbench.project.schema import Manifest, Timeline

MINIMAL = {
    "schema": 1,
    "id": "mini",
    "name": "Mini",
    "workbench": ">=0.1,<0.2",
    "frequencies": [{"id": "main", "label": "Main", "hz": 433400000, "bandwidth_hz": 12500}],
}


def timeline(*steps) -> dict:
    return {"name": "T", "frequency": "main", "steps": list(steps)}


def test_example_projects_load():
    uv5r = load_project(UV5R)
    assert uv5r.id == "uv5r-mini-messaging"
    assert uv5r.manifest.firmware.expects == "0.9.2-rc.1"
    assert [step.id for step in uv5r.timelines["bench2"].steps][:4] == ["ra", "kv", "v1", "v2"]
    assert [item.name for item in uv5r.analysers] == ["fsk_frame_timing"]
    assert uv5r.analysers[0].version == "1.0.0" and uv5r.analysers[0].sidecar and uv5r.analysers[0].has_test
    assert uv5r.decode_profile_files == ["decode-profiles/bk4819-2fsk@2.json"]
    assert uv5r.readme.startswith("# UV-5R")
    assert [test.kind for test in uv5r.manifest.tests] == ["threshold", "threshold", "threshold", "python", "python"]
    assert uv5r.manifest.tests[0].pass_.startswith("levels.rms_dev_audio_hz")

    dm32 = load_project(DM32)
    assert dm32.manifest.dongle.offset_hz == 60000 and dm32.manifest.dongle.gain_db == "auto"
    send = next(step for step in dm32.timelines["rxa"].steps if step.id == "send")
    assert (send.cue_s, send.cue_text) == (5, "press OK")
    assert dm32.timelines["rxa"].recording.from_ == "boot" and dm32.timelines["rxa"].recording.stop_after_s == 5
    assert dm32.manifest.actions["rx-chain"].results.path == "{run_dir}/results/rx_chain.json"


def test_built_in_default_project_loads():
    default = next(item for item in builtin_projects() if item.id == "default")
    assert default.id == "default" and default.builtin
    assert default.manifest.decode_profiles == ["bk4819-2fsk@1"]


def test_dump_writes_the_json_names():
    dumped = load_project(UV5R).manifest.model_dump(exclude_none=True)
    assert dumped["schema"] == 1 and "schema_" not in dumped
    assert dumped["tests"][0]["pass"] and "pass_" not in dumped["tests"][0]


@pytest.mark.parametrize(
    "change",
    [
        lambda m: m.update(colour="red"),
        lambda m: m["frequencies"][0].update(khz=1),
        lambda m: m.update(firmware={"name": "x", "expects": "1", "serial": "no"}),
        lambda m: m.update(tests=[{"id": "t", "kind": "threshold", "pass": "a", "typo": 1}]),
        lambda m: m.update(timelines={"x": "t.json"}, actions={"a": {"kind": "action", "argv": ["x"], "shell": True}}),
    ],
)
def test_unknown_keys_are_errors(change):
    manifest = {**MINIMAL, "frequencies": [dict(MINIMAL["frequencies"][0])]}
    change(manifest)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Manifest.model_validate(manifest)


@pytest.mark.parametrize(
    "change, text",
    [
        (lambda m: m.update(schema=2), "Input should be 1"),
        (lambda m: m.update(id="Not A Slug"), "String should match pattern"),
        (lambda m: m.update(frequencies=[]), "at least 1 item"),
        (lambda m: m.pop("workbench"), "Field required"),
        (lambda m: m.update(tags={"bandwidth": {"values": [1], "pattern": "x"}}), "not both"),
        (lambda m: m.update(tags={"x": {"pattern": "("}}), "not a valid regular expression"),
        (lambda m: m.update(markers=[{"key": "0", "label": "x"}]), "String should match pattern"),
        (lambda m: m.update(actions={"a": {"kind": "run", "argv": ["x"]}}), "'action' or 'check'"),
        (lambda m: m.update(actions={"a": {"kind": "action", "argv": []}}), "at least 1 item"),
        (lambda m: m.update(actions={"a": {"kind": "action", "argv": ["x"], "env": ["lower"]}}), "String should match"),
        (lambda m: m.update(actions={"a": {"kind": "action", "argv": ["x"], "timeout_s": 4000}}), "less than or equal"),
        (lambda m: m.update(analysers={"x": {"timeout_s": 601}}), "less than or equal"),
        (lambda m: m.update(tests=[{"id": "t", "kind": "magic"}]), "does not match any of the expected tags"),
        (lambda m: m.update(decode_profiles=["no-version"]), "String should match pattern"),
    ],
)
def test_shape_errors(change, text):
    manifest = {**MINIMAL}
    change(manifest)
    with pytest.raises(ValidationError, match=text):
        Manifest.model_validate(manifest)


def test_minimal_manifest_gets_defaults():
    manifest = Manifest.model_validate(MINIMAL)
    assert manifest.decode_profiles == ["bk4819-2fsk@1"]
    assert manifest.tests == [] and manifest.actions == {} and manifest.timelines == {}


def test_mode_settings_round_trip_with_options():
    analysers = {
        "nxdn": {"mode": "off"},
        "p25": {"mode": "expect"},
        "ssb": {"mode": "detect", "options": {"sideband": "usb"}},
        "levels": {},
    }
    manifest = Manifest.model_validate({**MINIMAL, "analysers": analysers})
    dumped = manifest.model_dump(exclude_none=True)["analysers"]
    assert [dumped[name].get("mode") for name in analysers] == ["off", "expect", "detect", None]
    assert dumped["ssb"]["options"] == {"sideband": "usb"}


@pytest.mark.parametrize(
    ("name", "mode"), [("am", None), ("fm", False), ("dmr", "Expect"), ("levels", "off"), ("own_analyser", "detect")]
)
def test_mode_settings_reject_invalid_values_and_unsupported_analysers(name, mode):
    with pytest.raises(ValidationError, match="mode"):
        Manifest.model_validate({**MINIMAL, "analysers": {name: {"mode": mode}}})


def test_cue_s_is_accepted_on_action_steps_and_refused_elsewhere():
    action = {"id": "s", "block": "action", "action": "send", "text": "Send", "cue_s": 5, "cue_text": "press OK"}
    assert Timeline.model_validate(timeline(action)).steps[0].cue_s == 5
    assert Timeline.model_validate(timeline({**action, "cue_s": 0.5, "cue_text": None})).steps[0].cue_s == 0.5
    others = [
        {"id": "p", "block": "prompt", "text": "x"},
        {"id": "t", "block": "timer", "text": "x", "seconds": 3},
        {"id": "i", "block": "input", "text": "x", "bind": "run", "fields": [{"name": "n", "type": "int"}]},
        {"id": "g", "block": "set-tags", "text": "x", "tags": {"a": 1}},
        {"id": "c", "block": "check", "text": "x", "action": "chk"},
        {"id": "a", "block": "analyse", "text": "x"},
    ]
    for step in others:
        assert Timeline.model_validate(timeline(step))
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            Timeline.model_validate(timeline({**step, "cue_s": 5}))
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            Timeline.model_validate(timeline({**step, "cue_text": "x"}))


def test_a_timer_can_start_by_itself():
    step = {"id": "t", "block": "timer", "text": "x", "seconds": 3}
    assert Timeline.model_validate(timeline(step)).steps[0].auto_start is False
    assert Timeline.model_validate(timeline({**step, "auto_start": True})).steps[0].auto_start is True
    assert Timeline.model_validate(timeline({**step, "auto_advance": True})).steps[0].auto_advance is True


def test_a_key_up_prompt_can_move_on_by_itself():
    step = {"id": "p", "block": "prompt", "text": "x", "expect": {"keyups": 2}, "auto_advance": True}
    parsed = Timeline.model_validate(timeline(step)).steps[0]
    assert parsed.auto_advance is True and parsed.advance_after_s == 2
    assert Timeline.model_validate(timeline({**step, "advance_after_s": 0.5})).steps[0].advance_after_s == 0.5
    assert Timeline.model_validate(timeline({**step, "advance_after_s": 0})).steps[0].advance_after_s == 0


@pytest.mark.parametrize(
    "step, text",
    [
        ({"id": "s", "block": "action", "action": "a", "text": "x", "cue_s": -1}, "greater than or equal to 0"),
        ({"id": "s", "block": "action", "action": "a", "text": "x", "cue_s": 5, "cue_text": "x" * 21}, "at most 20"),
        ({"id": "s", "block": "action", "action": "a", "text": "x", "cue_text": "now"}, "needs 'cue_s'"),
        ({"id": "s", "block": "timer", "text": "x", "seconds": 0}, "greater than or equal to 1"),
        ({"id": "s", "block": "timer", "text": "x", "seconds": 3601}, "less than or equal to 3600"),
        ({"id": "s", "block": "timer", "text": "x", "seconds": 3, "auto_start": "yes"}, "valid boolean"),
        ({"id": "s", "block": "timer", "text": "x", "seconds": 3, "auto_advance": 1}, "valid boolean"),
        ({"id": "s", "block": "prompt", "text": "x", "auto_advance": True}, "auto_advance needs expect"),
        (
            {"id": "s", "block": "prompt", "text": "x", "auto_advance": True, "expect": {"keyups": 0}},
            "with n of 1 or more",
        ),
        (
            {
                "id": "s",
                "block": "prompt",
                "text": "x",
                "auto_advance": True,
                "expect": {"keyups": 1},
                "advance_after_s": 61,
            },
            "less than or equal to 60",
        ),
        ({"id": "s", "block": "prompt", "text": "x", "advance_after_s": -1}, "greater than or equal to 0"),
        ({"id": "s", "block": "prompt", "text": "x", "expect": {"keyups": 1}, "auto_advance": "true"}, "valid boolean"),
        ({"id": "s", "block": "set-tags", "text": "x"}, "either 'tags'"),
        ({"id": "s", "block": "set-tags", "text": "x", "tags": {"a": 1}, "choose": {"a": [1]}}, "either 'tags'"),
        (
            {"id": "s", "block": "input", "text": "x", "bind": "run", "fields": [{"name": "n", "type": "choice"}]},
            "options",
        ),
        (
            {"id": "s", "block": "input", "text": "x", "bind": "sideways", "fields": [{"name": "n", "type": "int"}]},
            "latest-keyup",
        ),
        (
            {"id": "s", "block": "input", "text": "x", "bind": "run", "fields": [{"name": "n", "type": "screen-log"}]},
            "needs a 'screen'",
        ),
        (
            {
                "id": "s",
                "block": "input",
                "text": "x",
                "bind": "run",
                "fields": [{"name": "n", "type": "text", "screen": "d890-list@1"}],
            },
            "belongs to 'screen-log' fields only",
        ),
        (
            {
                "id": "s",
                "block": "input",
                "text": "x",
                "bind": "run",
                "fields": [{"name": "n", "type": "screen-log", "screen": "d890-list@1", "options": ["a"]}],
            },
            "belongs to 'choice' fields only",
        ),
        ({"id": "s", "block": "juggle", "text": "x"}, "does not match any of the expected tags"),
        ({"id": "s", "text": "x"}, "Unable to extract tag"),
    ],
)
def test_step_errors(step, text):
    with pytest.raises(ValidationError, match=text):
        Timeline.model_validate(timeline(step))


def test_recording_window_defaults_and_names():
    parsed = Timeline.model_validate(timeline({"id": "p", "block": "prompt", "text": "x"}))
    assert (parsed.recording.from_, parsed.recording.to, parsed.recording.max_s) == ("start", "end", 3600)
    assert parsed.model_dump()["recording"]["from"] == "start"


def test_snapshot_holds_manifest_timelines_and_file_hashes():
    project = load_project(UV5R)
    snap = snapshot(project)
    assert snap["manifest"]["id"] == "uv5r-mini-messaging"
    assert snap["timelines"]["bench2"]["steps"][0]["id"] == "ra"
    assert snap["path"] == str(UV5R.resolve()) and snap["builtin"] is False
    assert set(snap["files"]) == {
        "project.json",
        "timelines/bench2.json",
        "analysers/fsk_frame_timing.py",
        "analysers/fsk_frame_timing.md",
        "analysers/fsk_frame_timing_test.py",
        "decode-profiles/bk4819-2fsk@2.json",
        "tests/seq_increments.py",
        "tests/seq_increments.md",
        "tests/rx_matches_air.py",
        "tests/rx_matches_air.md",
    }
    for name, digest in snap["files"].items():
        assert digest == hashlib.sha256((UV5R / name).read_bytes()).hexdigest()
    assert snap["content_hash"] == project.content_hash == current_hash(project.dir)


def test_content_hash_follows_block_files_and_ignores_the_readme(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    before = load_project(folder).content_hash
    (folder / "README.md").write_text("changed\n", encoding="utf-8")
    assert current_hash(folder) == before
    (folder / "analysers" / "fsk_frame_timing.md").write_text("changed\n", encoding="utf-8")
    assert current_hash(folder) != before
    after_sidecar = current_hash(folder)
    edit_manifest(folder, lambda m: m.update(description="new words"))
    assert current_hash(folder) != after_sidecar
    (folder / "project.json").write_text("{ not json", encoding="utf-8")
    assert current_hash(folder)  # still answers when the manifest no longer parses


def test_loading_never_runs_project_code(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    marker = tmp_path / "ran"
    (folder / "analysers" / "boom.py").write_text(f'VERSION = "2.0"\nopen({str(marker)!r}, "w")\nraise SystemExit\n')
    (folder / "analysers" / "boom.md").write_text("Boom\n")
    project = load_project(folder)
    assert next(item for item in project.analysers if item.name == "boom").version == "2.0"
    assert not marker.exists()


def test_a_timeline_that_fails_the_schema_stops_the_load(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "timelines" / "bench2.json").write_text('{"name": "x"}', encoding="utf-8")
    with pytest.raises(ProjectError) as caught:
        load_project(folder)
    assert caught.value.problems[0].where.startswith("timelines/bench2.json")
    (folder / "timelines" / "bench2.json").unlink()
    with pytest.raises(ProjectError, match="File not found"):
        load_project(folder)


def test_workbench_range_is_tested_against_the_release_version():
    manifest = Manifest.model_validate(MINIMAL)
    assert compatibility(manifest, "0.1.0.dev0") is None
    assert compatibility(manifest, "0.1.7") is None
    assert compatibility(manifest, "0.2.0") == "made for workbench >=0.1,<0.2, this is 0.2.0"
    assert "not valid" in compatibility(Manifest.model_validate({**MINIMAL, "workbench": "soon"}), "0.1.0")


def test_a_screen_log_field_names_a_preset_and_screens_load_from_project_json():
    field = {"name": "log", "type": "screen-log", "screen": "d890-list@1"}
    step = {"id": "s", "block": "input", "text": "x", "bind": "run", "fields": [field]}
    assert Timeline.model_validate(timeline(step)).steps[0].fields[0].screen == "d890-list@1"
    preset = {
        "label": "P",
        "size": [10, 10],
        "regions": [{"name": "r", "box": [0, 0, 10, 10]}],
        "sample": [[1, "a"], [None, "b"]],
    }
    manifest = Manifest.model_validate({**MINIMAL, "screens": {"mine": preset}})
    assert manifest.screens["mine"].sample == [(1, "a"), (None, "b")]
    assert manifest.model_dump()["screens"]["mine"]["regions"][0]["box"] == [0, 0, 10, 10]


def _preset(box=None, **change):
    base = {"label": "P", "size": [10, 10], "regions": [{"name": "r", "box": box or [0, 0, 5, 5]}]}
    return {**base, **change}


@pytest.mark.parametrize(
    "preset, text",
    [
        (_preset([0, 0, 10]), "four whole numbers"),
        (_preset([0, 0, 0, 5]), "greater than or equal to 1"),
        (_preset([-1, 0, 5, 5]), "greater than or equal to 0"),
        (_preset(regions=[]), "at least 1 item"),
        (_preset(size=[3000, 10]), "less than or equal to 2048"),
        (_preset(rows={"count": 21, "pitch": 1, "first_y": 0, "max_chars": 5}), "less than or equal to 20"),
    ],
)
def test_a_bad_screen_preset_is_refused(preset, text):
    with pytest.raises(ValidationError, match=text):
        Manifest.model_validate({**MINIMAL, "screens": {"mine": preset}})


@pytest.mark.parametrize("mode", ["off", "detect", "expect"])
def test_lora_mode_and_choices_round_trip(mode):
    settings = {"mode": mode, "options": {"sf": 11, "bw_hz": 250_000}}
    manifest = Manifest.model_validate({**MINIMAL, "analysers": {"lora": settings}})
    assert manifest.model_dump(exclude_none=True)["analysers"]["lora"]["mode"] == mode
    assert manifest.analysers["lora"].options == settings["options"]
