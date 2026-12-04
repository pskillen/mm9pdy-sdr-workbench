"""Review fixes for projects: lock order, hostile files, plain error messages and the smaller validate checks."""

import json
import time
from threading import Event, Thread

import pytest

from tests.project_helpers import DM32, UV5R, copy_project, edit_json, edit_manifest
from tests.test_runs_api import authorize, make_client
from workbench.config import Config
from workbench.project import load_project, read_project, validate_project
from workbench.project.loader import MAX_JSON_BYTES
from workbench.project.validate import runs_command_string
from workbench.server.projects import ProjectError, ProjectManager
from workbench.server.recording import RecordingError, RunRequest


def test_starting_runs_and_switching_projects_at_once_never_deadlocks(tmp_path):
    other = copy_project(DM32, tmp_path / "other")
    with make_client(tmp_path / "data", projects=[UV5R, other]) as client:
        authorize(client)
        wb = client.app.state.wb
        stop = Event()
        errors = []

        def runs():
            while not stop.is_set():
                try:
                    wb.recording.start(RunRequest())
                    wb.recording.stop()
                except (RecordingError, ProjectError):
                    pass
                except Exception as error:  # noqa: BLE001
                    errors.append(error)
                    return

        def switches(ids):
            while not stop.is_set():
                for project_id in ids:
                    try:
                        wb.recording.select_project(project_id)
                    except ProjectError:
                        pass  # refused while a run is recording
                    except Exception as error:  # noqa: BLE001
                        errors.append(error)
                        return

        threads = [
            Thread(target=runs, daemon=True),
            Thread(target=switches, args=(["uv5r-mini-messaging", "default"],), daemon=True),
            Thread(target=switches, args=(["dm32-m17-rx", "default"],), daemon=True),
        ]
        for thread in threads:
            thread.start()
        time.sleep(4)
        stop.set()
        for thread in threads:
            thread.join(timeout=30)
        assert not any(thread.is_alive() for thread in threads), "a start and a switch are waiting on each other"
        assert not errors, errors
        assert client.get("/api/projects").status_code == 200


def deep(depth):
    return "[" * depth + "]" * depth


def test_deeply_nested_json_is_a_problem_not_a_crash(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "timelines" / "bench2.json").write_text(deep(100_000), encoding="utf-8")
    report = validate_project(folder)
    assert any("nested too deeply" in item.message and item.where == "timelines/bench2.json" for item in report.errors)
    (folder / "project.json").write_text(deep(100_000), encoding="utf-8")
    report = validate_project(folder)
    assert [item.message for item in report.errors] == ["The JSON is nested too deeply"] and report.errors[0].fix


def test_project_json_may_nest_64_levels_and_not_65(tmp_path):
    # The limit is the loader's own, not the interpreter's stack, so it holds on every machine.
    folder = copy_project(UV5R, tmp_path / "p")
    timeline = folder / "timelines" / "bench2.json"
    timeline.write_text(deep(64), encoding="utf-8")
    assert not any("nested too deeply" in item.message for item in validate_project(folder).errors)
    timeline.write_text(deep(65), encoding="utf-8")
    assert any(
        "nested too deeply" in item.message and item.where == "timelines/bench2.json"
        for item in validate_project(folder).errors
    )


def test_a_bad_registered_project_does_not_stop_the_server_starting(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "project.json").write_text(deep(100_000), encoding="utf-8")
    with make_client(tmp_path / "data", projects=[folder, UV5R]) as client:
        authorize(client)
        rows = client.get("/api/projects").json()
        assert [row["id"] for row in rows] == ["default", "demo", "p", "uv5r-mini-messaging"]
        bad = next(row for row in rows if row["id"] == "p")
        assert not bad["selectable"] and "nested too deeply" in bad["errors"][0]["message"]
        assert client.post("/api/projects/current", json={"id": "uv5r-mini-messaging"}).status_code == 200
    ProjectManager(Config(data_dir=tmp_path / "again", projects=[folder]), None)  # and at construction


def test_files_over_the_size_cap_are_refused(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "timelines" / "bench2.json").write_text(" " * (MAX_JSON_BYTES + 1), encoding="utf-8")
    [problem] = [item for item in validate_project(folder).errors if item.where == "timelines/bench2.json"]
    assert "the limit is 1,048,576" in problem.message
    (folder / "project.json").write_text(" " * (MAX_JSON_BYTES + 1), encoding="utf-8")
    assert "the limit is" in validate_project(folder).errors[0].message


def test_a_large_readme_is_cut_short(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "README.md").write_text("x" * 1_000_000, encoding="utf-8")
    project, problems = read_project(folder)
    assert not problems and len(project.readme) == 256 * 1024


def test_a_readme_that_is_a_symlink_is_not_served(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret", encoding="utf-8")
    folder = copy_project(UV5R, tmp_path / "p")
    (folder / "README.md").unlink()
    (folder / "README.md").symlink_to(secret)
    assert load_project(folder).readme is None
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        body = client.get("/api/projects/uv5r-mini-messaging").json()
        assert body["readme"] is None and "top secret" not in json.dumps(body)


def test_a_symlinked_analyser_or_sidecar_is_reported_and_not_served(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("outside text", encoding="utf-8")
    folder = copy_project(UV5R, tmp_path / "p")
    sidecar = folder / "analysers" / "fsk_frame_timing.md"
    sidecar.unlink()
    sidecar.symlink_to(outside)
    report = validate_project(folder)
    assert any(
        item.where == "analysers/fsk_frame_timing.md" and "symbolic link" in item.message for item in report.errors
    )
    with make_client(tmp_path / "data", projects=[folder]) as client:
        authorize(client)
        body = client.get("/api/projects/uv5r-mini-messaging").json()
        assert body["analysers"][0]["sidecar_text"] is None


def messages(folder):
    return {item.where: (item.message, item.fix) for item in validate_project(folder).errors}


def test_wrong_types_are_said_plainly(tmp_path):
    folder = copy_project(DM32, tmp_path / "p")
    edit_manifest(folder, lambda m: m["frequencies"][0].update(hz="433.4M"))
    found = messages(folder)
    assert list(found) == ["project.json: frequencies[0].hz"]
    assert found["project.json: frequencies[0].hz"][0] == "`hz` must be a number of hertz, for example 433400000"

    edit_manifest(folder, lambda m: m["frequencies"][0].update(hz=433400000) or m["dongle"].update(gain_db="loud"))
    found = messages(folder)
    assert list(found) == ["project.json: dongle.gain_db"]
    assert found["project.json: dongle.gain_db"][0] == '`gain_db` must be a number of dB, or "auto"'

    edit_manifest(folder, lambda m: m["dongle"].update(gain_db="auto", ppm="2"))
    assert messages(folder)["project.json: dongle.ppm"][0] == "`ppm` must be a whole number"

    edit_manifest(folder, lambda m: m["dongle"].update(ppm=0) or m.update(id="My Bench"))
    message, fix = messages(folder)["project.json: id"]
    assert message.startswith("`id` must be a slug such as `my-bench`") and "slug" in fix

    edit_manifest(folder, lambda m: m.update(id="dm32-m17-rx") or m["actions"]["send6"].update(env=["lab_src"]))
    assert messages(folder)["project.json: actions.send6.env[0]"][0] == "`env` must be UPPER_SNAKE_CASE like `LAB_SRC`"

    (folder / "project.json").write_text("[]", encoding="utf-8")
    assert messages(folder)["project.json"][0] == "The file must hold a JSON object"
    (folder / "project.json").write_text("{}", encoding="utf-8")
    assert "`schema`" in " ".join(item.fix for item in validate_project(folder).errors)  # missing fields still say Add


def test_a_timeline_with_a_wrong_type_is_plain_too(tmp_path):
    folder = copy_project(DM32, tmp_path / "p")
    edit_json(folder / "timelines/rxa.json", lambda t: t["steps"][6].update(seconds="eight"))
    [(message, _)] = [v for k, v in messages(folder).items() if "seconds" in k]
    assert message == "`seconds` must be a whole number"


def test_a_tag_pattern_that_can_hang_is_refused(tmp_path):
    folder = copy_project(UV5R, tmp_path / "p")
    edit_manifest(folder, lambda m: m["tags"].update(nasty={"pattern": "(a+)+$"}))
    started = time.monotonic()
    report = validate_project(folder)
    assert time.monotonic() - started < 5
    assert any("can make matching hang" in item.message for item in report.errors)


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["bash", "-c", "x"], True),
        (["bash", "-lc", "x"], True),
        (["sh", "-ec", "x"], True),
        (["/bin/zsh", "-c", "x"], True),
        (["env", "bash", "-c", "x"], True),
        (["env", "-i", "FOO=1", "sh", "-c", "x"], True),
        (["bash", "script.sh"], False),
        (["bash", "--norc", "script.sh"], False),
        (["python3", "-c", "print(1)"], False),
    ],
)
def test_a_shell_given_a_command_string_is_recognised(argv, expected):
    assert runs_command_string(argv) is expected


def test_validate_takes_the_manifest_path_as_well_as_the_folder(tmp_path):
    assert validate_project(UV5R / "project.json").ok
    assert validate_project(UV5R / "project.json").warnings == []
