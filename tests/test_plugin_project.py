"""What the project format says about plug-ins: `references`, the checks `validate` makes, the project hash and the export."""

import json

import pytest
from plugin_helpers import IQ, make_project, with_project
from project_helpers import edit_manifest

from workbench.analysis import revs
from workbench.analysis.worker import analyse_run
from workbench.config import ConfigError, load_config
from workbench.project import validate_project
from workbench.project.loader import current_hash, load_project
from workbench.store.export import KEYUP_COLUMNS

KEYUP_COLUMNS_HEAD = list(KEYUP_COLUMNS)


def problems(report):
    return [(item.where, item.message) for item in [*report.errors, *report.warnings]]


def reference_project(tmp_path, relative="data/table.json"):
    project = make_project(tmp_path / "project", {"reference_reader": {"references": {"table": relative}}})
    (project / "data").mkdir()
    (project / "data" / "table.json").write_text('{"rows": [1]}', encoding="utf-8")
    return project


def test_a_project_with_a_reference_validates_clean(tmp_path):
    assert problems(validate_project(reference_project(tmp_path))) == []


@pytest.mark.parametrize("relative", ["../outside.json", "/etc/passwd", "data/missing.json", "data", "data/link.json"])
def test_validate_refuses_a_reference_that_leaves_the_project_or_is_not_a_file(tmp_path, relative):
    project = reference_project(tmp_path, relative)
    (tmp_path / "outside.json").write_text("{}", encoding="utf-8")
    (project / "data" / "link.json").symlink_to(tmp_path / "outside.json")
    report = validate_project(project)
    assert any("analysers.reference_reader.references.table" in where for where, _ in problems(report)), problems(
        report
    )
    assert all(item.fix for item in report.errors)


def test_a_built_in_analyser_takes_no_references(tmp_path):
    project = reference_project(tmp_path)
    edit_manifest(project, lambda m: m["analysers"].update({"levels": {"references": {"x": "data/table.json"}}}))
    assert any(
        "Built-in analysers take no reference files" in message for _, message in problems(validate_project(project))
    )


def test_the_project_hash_covers_the_reference_files(tmp_path):
    project = reference_project(tmp_path)
    before = current_hash(project)
    assert "data/table.json" in load_project(project).files
    (project / "data" / "table.json").write_text('{"rows": [1, 2]}', encoding="utf-8")
    assert current_hash(project) != before


def test_validate_checks_what_it_can_about_an_analyser_without_running_it(tmp_path):
    project = make_project(tmp_path / "project", {"wrong_scope": {}, "ok_all": {}})
    path = project / "analysers" / "ok_all.py"
    path.write_text(path.read_text().replace('NEEDS = ["iq", "audio"]', 'NEEDS = ["video"]'), encoding="utf-8")
    messages = [message for _, message in problems(validate_project(project))]
    assert any("SCOPE must be" in message for message in messages)
    assert any("NEEDS must be" in message for message in messages)
    (project / "analysers" / "ok_all.py").write_text('VERSION = "1"\n', encoding="utf-8")
    assert any("no analyse(keyup, ctx) function" in message for _, message in problems(validate_project(project)))
    (project / "analysers" / "ok_all.py").write_text("def analyse(:\n", encoding="utf-8")
    assert any("cannot be read as Python" in message for _, message in problems(validate_project(project)))


def test_an_analyser_file_may_not_take_a_built_in_name(tmp_path):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    (project / "analysers" / "levels.py").write_text('VERSION = "1"\n\n\ndef analyse(k, c):\n    return {}\n')
    (project / "analysers" / "levels.md").write_text("# levels\n")
    assert any("built-in analyser name" in message for _, message in problems(validate_project(project)))


@pytest.mark.parametrize("value", [0, 1000, "2G", True, 2**40])
def test_the_plugin_memory_setting_must_be_a_sensible_integer(tmp_path, value):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"plugin_memory_bytes": value}), encoding="utf-8")
    with pytest.raises(ConfigError, match="plugin_memory_bytes"):
        load_config(path)


def test_the_plugin_memory_setting_defaults_to_two_gib(tmp_path):
    assert load_config(tmp_path / "none.json").plugin_memory_bytes == 2 * 2**30


def test_the_export_lists_plugin_values_and_verdicts_beside_the_built_ins(tmp_path, make_run):
    project = make_project(tmp_path / "project", {"ok_all": {}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    results = json.loads((folder / "export" / "results.json").read_text(encoding="utf-8"))
    entry = results["keyups"][0]["values"]["ok_all"]
    assert entry["status"] == "ok" and entry["values"]["n"] == 1 and entry["verdict"]["status"] == "pass"
    assert "levels" in results["keyups"][0]["values"]
    assert any(item["name"] == "ok_all" and item["status"] == "ok" for item in results["analysers"])
    assert revs.current(folder) == 1


def test_keyups_csv_has_a_column_for_each_scalar_plugin_value(tmp_path, make_run):
    import csv
    import io

    project = make_project(tmp_path / "project", {"ok_all": {"options": {"answer": 42}}})
    folder = make_run(IQ)
    with_project(folder, project)
    analyse_run(folder, 1)
    text = (folder / "export" / "keyups.csv").read_text(encoding="utf-8")
    header = text.splitlines()[0].split(",")
    assert header[:15] == KEYUP_COLUMNS_HEAD
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["ok_all_n"] == "1" and row["ok_all_note"] == "short text" and row["ok_all_flag"] == "true"
    assert row["ok_all_option"] == "42" and row["ok_all_none"] == "" and float(row["ok_all_rms"]) > 0
    assert row["ok_all_has_levels"] == "true"
    # Only scalars become columns, in the built-ins' naming, sorted by value name; the verdict and series do not.
    own = [name for name in header if name.startswith("ok_all_")]
    assert own == sorted(own) and "ok_all_verdict" not in own and "ok_all_level" not in own
