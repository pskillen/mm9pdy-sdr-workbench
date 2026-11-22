"""The list of registered project folders, kept in the `projects` key of `config.json`.

Projects live anywhere on disk and are registered by path; their runs always live in the workbench's data dir.
Adding or removing a project rewrites `config.json` and keeps every other key as it was.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from workbench.config import ConfigError
from workbench.paths import default_config_path
from workbench.project.loader import ProjectError, builtin_projects, load_project, read_project


class RegistryError(ValueError):
    """A project cannot be added or removed. The message is in plain words."""


def _read(config_path: Path) -> dict:
    try:
        values = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ConfigError(f"Could not read config {config_path}: {error}") from error
    if not isinstance(values, dict):
        raise ConfigError(f"Could not read config {config_path}: it must be a JSON object")
    return values


def _write(config_path: Path, values: dict) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=config_path.parent, prefix=f".{config_path.name}-", delete=False
    ) as file:
        temporary = Path(file.name)
        try:
            json.dump(values, file, indent=2)
            file.write("\n")
            file.flush()
            os.replace(temporary, config_path)
        finally:
            temporary.unlink(missing_ok=True)


def _folder(entry: str, config_path: Path) -> Path:
    return (config_path.parent / Path(entry).expanduser()).resolve()


def _entries(values: dict, config_path: Path) -> list[str]:
    entries = values.get("projects", [])
    if not isinstance(entries, list) or not all(isinstance(item, str) for item in entries):
        raise ConfigError("projects must be a list of paths")
    return entries


def registered_ids(entries: list[str], config_path: Path) -> dict[str, Path]:
    """`{project id: folder}` for each entry that loads; one that does not is left out."""
    found = {}
    for entry in entries:
        project, _ = read_project(_folder(entry, config_path))
        if project is not None:
            found.setdefault(project.id, project.dir)
    return found


def add(project_path: str | Path, config_path: Path | None = None):
    """Register a project folder. It must load, and its id must not be one already registered (or `default`)."""
    config_path = (config_path or default_config_path()).expanduser()
    folder = Path(project_path).expanduser().resolve()
    try:
        project = load_project(folder)
    except ProjectError as error:
        raise RegistryError(
            f"{folder} is not a loadable project: {error}. Run `sdr-workbench validate {folder}`"
        ) from None
    values = _read(config_path)
    entries = _entries(values, config_path)
    if any(_folder(entry, config_path) == folder for entry in entries):
        raise RegistryError(f"{folder} is already registered")
    taken = {item.id for item in builtin_projects()} | set(registered_ids(entries, config_path))
    if project.id in taken:
        raise RegistryError(
            f"A project with the id {project.id!r} is already registered: change the id in {folder}/project.json"
        )
    values["projects"] = [*entries, str(folder)]
    _write(config_path, values)
    return project


def remove(project_id: str, config_path: Path | None = None) -> Path:
    """Unregister a project by id. Its folder and its runs are left alone."""
    config_path = (config_path or default_config_path()).expanduser()
    if project_id in {item.id for item in builtin_projects()}:
        raise RegistryError(f"{project_id!r} is built in and cannot be removed")
    values = _read(config_path)
    entries = _entries(values, config_path)
    for entry in entries:
        folder = _folder(entry, config_path)
        project, _ = read_project(folder)
        if (project.id if project is not None else folder.name) == project_id:
            values["projects"] = [item for item in entries if item != entry]
            _write(config_path, values)
            return folder
    raise RegistryError(f"No registered project has the id {project_id!r}")
