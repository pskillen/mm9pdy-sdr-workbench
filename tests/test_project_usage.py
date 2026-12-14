import json
from datetime import UTC, datetime

from workbench.server.project_usage import ProjectUsage


def test_usage_backfills_newest_run_once_and_counts_current_runs(tmp_path):
    for run, started in [("old", "2024-01-01T00:00:00+00:00"), ("new", "2025-01-01T00:00:00+00:00")]:
        folder = tmp_path / "runs" / "example" / run
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({"started": started}))
    usage = ProjectUsage(tmp_path)
    assert usage.get("example") == ("2025-01-01T00:00:00+00:00", 2)
    usage.touch("example")
    saved = json.loads((tmp_path / "project-usage.json").read_text())["example"]
    assert datetime.fromisoformat(saved) <= datetime.now(UTC)
    assert ProjectUsage(tmp_path).get("example") == (saved, 2)
    (tmp_path / "runs" / "example" / "old" / "run.json").unlink()
    assert usage.get("example") == (saved, 1)


def test_usage_remembers_identity_of_a_broken_project(tmp_path):
    usage = ProjectUsage(tmp_path)
    folder = tmp_path / "different-folder"
    usage.identity(folder, "project-id")
    assert ProjectUsage(tmp_path).identity(folder) == "project-id"
