import json

import pytest

from tests.project_helpers import BROKEN, DM32, UV5R, copy_project, edit_manifest
from workbench.cli import main
from workbench.project import registry


def run(tmp_path, *args):
    config = tmp_path / "config" / "config.json"
    return main(["--config", str(config), "--data", str(tmp_path / "data"), *args])


def test_validate_clean_exits_zero(tmp_path, capsys):
    assert run(tmp_path, "validate", str(UV5R)) == 0
    assert capsys.readouterr().out.strip() == f"{UV5R}: no problems"


def test_validate_with_only_warnings_exits_zero_and_prints_them(tmp_path, capsys):
    assert run(tmp_path, "validate", str(DM32)) == 0
    out = capsys.readouterr().out
    assert out.startswith("WARNING  project.json: dongle.gain_db")
    assert "fix: " in out and out.strip().endswith("0 error(s), 5 warning(s)")


def test_validate_errors_exit_one_and_each_has_a_fix(tmp_path, capsys):
    assert run(tmp_path, "validate", str(BROKEN)) == 1
    out = capsys.readouterr().out
    assert out.count("ERROR  ") == 44 and out.count("WARNING") == 5
    assert out.count("fix: ") == 49
    assert out.strip().endswith("44 error(s), 5 warning(s)")


def test_validate_json_shape(tmp_path, capsys):
    assert run(tmp_path, "validate", str(BROKEN), "--json") == 1
    body = json.loads(capsys.readouterr().out)
    assert set(body) == {"path", "ok", "errors", "warnings"} and body["ok"] is False
    assert {"where", "message", "fix"} == set(body["errors"][0])
    assert run(tmp_path, "validate", str(UV5R), "--json") == 0
    clean = json.loads(capsys.readouterr().out)
    assert clean["ok"] is True and clean["errors"] == [] and clean["warnings"] == []


def test_validate_a_missing_folder_is_an_error_with_a_fix(tmp_path, capsys):
    assert run(tmp_path, "validate", str(tmp_path / "nowhere")) == 1
    assert "Not a folder" in capsys.readouterr().out


def test_projects_add_list_remove(tmp_path, capsys):
    config = tmp_path / "config" / "config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"port": 9100, "dongle": {"ppm": 2}}), encoding="utf-8")
    assert run(tmp_path, "projects", "list") == 0
    assert capsys.readouterr().out.split() == [
        "default",
        "Default",
        "project",
        "built",
        "in",
        "demo",
        "Demo",
        "project",
        "built",
        "in",
    ]

    assert run(tmp_path, "projects", "add", str(UV5R)) == 0
    assert "Registered uv5r-mini-messaging" in capsys.readouterr().out
    saved = json.loads(config.read_text(encoding="utf-8"))
    assert saved == {"port": 9100, "dongle": {"ppm": 2}, "projects": [str(UV5R.resolve())]}

    assert run(tmp_path, "projects", "add", str(DM32)) == 0
    capsys.readouterr()
    assert run(tmp_path, "projects", "list", "--json") == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["id"] for row in rows] == ["default", "demo", "uv5r-mini-messaging", "dm32-m17-rx"]
    assert [row["builtin"] for row in rows] == [True, True, False, False]
    assert all(row["problem"] is None for row in rows)

    assert run(tmp_path, "projects", "remove", "uv5r-mini-messaging") == 0
    assert "untouched" in capsys.readouterr().out
    assert json.loads(config.read_text(encoding="utf-8"))["projects"] == [str(DM32.resolve())]
    assert UV5R.is_dir()


def test_adding_creates_the_config_file_when_missing(tmp_path):
    config = tmp_path / "deep" / "config.json"
    project = registry.add(UV5R, config)
    assert project.id == "uv5r-mini-messaging"
    assert json.loads(config.read_text(encoding="utf-8")) == {"projects": [str(UV5R.resolve())]}


def test_a_duplicate_id_or_path_is_refused(tmp_path, capsys):
    assert run(tmp_path, "projects", "add", str(UV5R)) == 0
    capsys.readouterr()
    copy = copy_project(UV5R, tmp_path / "copy")
    assert run(tmp_path, "projects", "add", str(copy)) == 2
    assert (
        "already registered" in capsys.readouterr().err
        and "uv5r-mini-messaging" in copy.joinpath("project.json").read_text()
    )
    assert run(tmp_path, "projects", "add", str(UV5R)) == 2
    assert "is already registered" in capsys.readouterr().err
    config = tmp_path / "config" / "config.json"
    assert json.loads(config.read_text(encoding="utf-8"))["projects"] == [str(UV5R.resolve())]


def test_the_built_in_id_is_taken(tmp_path, capsys):
    copy = copy_project(UV5R, tmp_path / "copy")
    edit_manifest(copy, lambda m: m.update(id="default"))
    assert run(tmp_path, "projects", "add", str(copy)) == 2
    assert "'default' is already registered" in capsys.readouterr().err


def test_a_project_that_does_not_load_is_refused(tmp_path, capsys):
    assert run(tmp_path, "projects", "add", str(BROKEN)) == 2
    err = capsys.readouterr().err
    assert "not a loadable project" in err and "validate" in err
    assert not (tmp_path / "config" / "config.json").exists()


def test_remove_unknown_and_built_in(tmp_path, capsys):
    assert run(tmp_path, "projects", "remove", "nope") == 2
    assert "No registered project has the id 'nope'" in capsys.readouterr().err
    assert run(tmp_path, "projects", "remove", "default") == 2
    assert "built in" in capsys.readouterr().err


def test_list_flags_a_registered_project_that_stopped_loading(tmp_path, capsys):
    copy = copy_project(UV5R, tmp_path / "copy")
    assert run(tmp_path, "projects", "add", str(copy)) == 0
    (copy / "project.json").write_text("{", encoding="utf-8")
    capsys.readouterr()
    assert run(tmp_path, "projects", "list") == 0
    assert "PROBLEM project.json: Not valid JSON" in capsys.readouterr().out
    assert run(tmp_path, "projects", "remove", "copy") == 0  # an unloadable one is removed by its folder name


def test_add_and_remove_need_a_target():
    with pytest.raises(SystemExit):
        main(["projects", "add"])
    with pytest.raises(SystemExit):
        main(["projects", "remove"])
