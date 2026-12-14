"""Last use of projects, independent of their registration and run lifetime."""

import json
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

from workbench.store.paths import PathError, inside
from workbench.store.runs import SLUG, write_json


class ProjectUsage:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = inside(data_dir, Path("project-usage.json"))
        self.lock = RLock()
        self.values = None

    def _runs(self, project_id: str) -> tuple[int, str | None]:
        if not SLUG.fullmatch(project_id):
            return 0, None
        try:
            root = inside(self.data_dir, Path("runs") / project_id)
            folders = list(root.iterdir())
        except (OSError, PathError):
            return 0, None
        dates = []
        count = 0
        for folder in folders:
            try:
                if folder.is_symlink() or not folder.is_dir() or not SLUG.fullmatch(folder.name):
                    continue
                run = inside(root, Path(folder.name) / "run.json")
                record = json.loads(run.read_text(encoding="utf-8"))
                started = datetime.fromisoformat(record["started"])
                if started.tzinfo is None:
                    started = started.replace(tzinfo=UTC)
                dates.append(started.astimezone(UTC))
                count += 1
            except (OSError, ValueError, KeyError, TypeError, AttributeError, PathError):
                continue
        return count, max(dates).isoformat() if dates else None

    def _load(self):
        if self.values is not None:
            return
        try:
            values = json.loads(self.path.read_text(encoding="utf-8"))
            self.values = values if isinstance(values, dict) else {}
        except (OSError, ValueError):
            self.values = {}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json(self.path, self.values)
        except OSError:
            pass

    def get(self, project_id: str) -> tuple[str | None, int]:
        with self.lock:
            self._load()
            count, newest = self._runs(project_id)
            if project_id not in self.values:
                self.values[project_id] = newest
                self._save()
            value = self.values[project_id]
            return value if isinstance(value, str) else None, count

    def identity(self, folder: Path, project_id: str | None = None) -> str | None:
        with self.lock:
            self._load()
            paths = self.values.setdefault("_paths", {})
            if not isinstance(paths, dict):
                paths = self.values["_paths"] = {}
            key = str(folder.expanduser().resolve())
            if project_id is not None and paths.get(key) != project_id:
                paths[key] = project_id
                self._save()
            found = paths.get(key)
            return found if isinstance(found, str) and SLUG.fullmatch(found) else None

    def touch(self, project_id: str):
        with self.lock:
            self._load()
            self.values[project_id] = datetime.now(UTC).isoformat()
            self._save()
