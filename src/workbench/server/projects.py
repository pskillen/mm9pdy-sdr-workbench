"""The projects the server knows: the built-in default plus every folder registered in `config.json`.

The manager keeps one project *current*: new runs start under it, take its frequency and dongle defaults and snapshot
it. The current project is loaded once and reloaded when a run starts; if its folder changes in between, the state
part says `changed_on_disk` (checked on every projects request and every 10 s) and the next run picks the edit up.
Nothing in a project is ever run here.
"""

from __future__ import annotations

import json
import re
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, RLock, Thread

from workbench.analysis import plugins
from workbench.config import Config, ConfigError, load_config
from workbench.project import (
    Problem,
    Project,
    builtin_projects,
    check_project,
    compatibility,
    current_hash,
    read_project,
    read_text_limited,
)
from workbench.project.validate import Report
from workbench.server import project_view
from workbench.server.project_usage import ProjectUsage
from workbench.server.ws import Hub
from workbench.store.runs import SLUG, write_json

CHECK_SECONDS = 10
DEFAULT_ID = "default"
_SIDECAR_LIMIT = 100_000


class ProjectError(ValueError):
    """A project request that cannot be done. The message is in plain words; `status` is the HTTP code."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


@dataclass
class _Entry:
    id: str
    name: str
    folder: Path
    builtin: bool
    project: Project | None
    problems: list[Problem]
    report: Report = field(default_factory=Report)

    @property
    def selectable(self) -> bool:
        return self.project is not None and not self.problems


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")[:64] or "project"


def _read_text(project: Project, relative: str | None) -> str | None:
    return None if relative is None else read_text_limited(project.dir, relative, _SIDECAR_LIMIT)


class ProjectManager:
    def __init__(self, cfg: Config, hub: Hub, *, demo: bool = False):
        self.cfg = cfg
        self.demo = demo
        self.hub = hub
        self._lock = RLock()
        self._state_file = cfg.data_dir / "current-project.json"
        self.usage = ProjectUsage(cfg.data_dir)
        self._changed = False
        self._stop = Event()
        self._thread: Thread | None = None
        self._loaded = self._startup_project()

    # -- lifecycle --

    def startup(self) -> None:
        self._publish()

    def start_watching(self) -> None:
        self._thread = Thread(target=self._watch, name="project-watch", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _watch(self) -> None:
        while not self._stop.wait(CHECK_SECONDS):
            with suppress(Exception):  # a bad folder must not stop the watch
                self.check_changed()

    # -- what is known --

    def _scan(self) -> list[_Entry]:
        entries: list[_Entry] = []
        seen: set[str] = set()
        loaded = getattr(self, "_loaded", None)
        for project in builtin_projects(include_demo=self.demo):
            seen.add(project.id)
            entries.append(self._entry(project.id, project.dir, project, [], True))
        for folder in self.cfg.projects:
            try:
                project, problems = read_project(folder)
            except Exception as error:  # noqa: BLE001 - one bad folder must never stop the server starting
                project, problems = (
                    None,
                    [
                        Problem(
                            str(folder),
                            f"Could not be read ({type(error).__name__})",
                            "Run `sdr-workbench validate` on it",
                        )
                    ],
                )
            name = None
            if project is not None and project.id in seen:
                problems = [
                    *problems,
                    Problem(
                        "project.json: id",
                        f"Another project already uses the id {project.id!r}",
                        "Give this project its own id, or remove the other one with `sdr-workbench projects remove`",
                    ),
                ]
                identity = _slug(Path(folder).name)
            elif project is not None:
                identity = project.id
                self.usage.identity(Path(folder), identity)
            elif loaded is not None and loaded.dir == Path(folder).expanduser().resolve():
                identity, name = loaded.id, loaded.name  # the current project, whose folder stopped loading
            else:
                identity = self.usage.identity(Path(folder)) or _slug(Path(folder).name)
            while identity in seen:
                identity += "-x"
            seen.add(identity)
            entries.append(self._entry(identity, folder, project, problems, False, name))
        return entries

    def _entry(self, identity, folder, project, problems, builtin, name=None) -> _Entry:
        try:
            report = (
                check_project(project, problems, data_dir=self.cfg.data_dir)
                if project is not None
                else Report(problems)
            )
        except Exception as error:  # noqa: BLE001
            report = Report(
                [
                    *problems,
                    Problem(
                        str(folder),
                        f"Could not be checked ({type(error).__name__})",
                        "Run `sdr-workbench validate` on it",
                    ),
                ]
            )
        shown = project.name if project else (name or Path(folder).name)
        return _Entry(identity, shown, Path(folder), builtin, project, problems, report)

    def _startup_project(self) -> Project:
        wanted = DEFAULT_ID
        try:
            wanted = json.loads(self._state_file.read_text(encoding="utf-8")).get("id", DEFAULT_ID)
        except (OSError, ValueError, AttributeError):
            pass
        entries = self._scan()
        chosen = next((e for e in entries if e.id == wanted and e.selectable), None)
        chosen = chosen or next(e for e in entries if e.id == DEFAULT_ID)
        return chosen.project

    @property
    def current(self) -> Project:
        with self._lock:
            return self._loaded

    @property
    def current_id(self) -> str:
        return self.current.id

    def _find(self, project_id: str) -> _Entry:
        if not SLUG.fullmatch(project_id or ""):
            raise ProjectError("That is not a project id", 404)
        for entry in self._scan():
            if entry.id == project_id:
                return entry
        raise ProjectError(f"No project has the id {project_id!r}", 404)

    # -- state --

    def state_value(self) -> dict:
        project = self.current
        manifest = project.manifest
        return {
            "id": project.id,
            "name": project.name,
            "read_only": compatibility(manifest) is not None,
            "reason": compatibility(manifest),
            "workbench": manifest.workbench,
            "firmware": manifest.firmware.model_dump(exclude_none=True) if manifest.firmware else None,
            "frequencies": [item.model_dump(exclude_none=True) for item in manifest.frequencies],
            "markers": [item.model_dump(exclude_none=True) for item in manifest.markers],
            "timelines": [
                {
                    "id": key,
                    "name": timeline.name,
                    "steps": len(timeline.steps),
                }
                for key, timeline in project.timelines.items()
            ],
            "changed_on_disk": self._changed,
        }

    def _publish(self) -> None:
        self.hub.publish_state("project", self.state_value())

    def check_changed(self) -> bool:
        """Whether the current project's folder no longer matches what was loaded. Publishes when that changes."""
        with self._lock:
            project = self._loaded
            changed = not project.builtin and current_hash(project.dir) != project.content_hash
            if changed != self._changed:
                self._changed = changed
                self._publish()
            return changed

    # -- requests --

    def list(self) -> list[dict]:
        self.check_changed()
        current = self.current_id
        rows = []
        for entry in self._scan():
            last_used, run_count = self.usage.get(entry.id)
            rows.append(
                {
                    **self._item(entry, current),
                    "last_used": last_used,
                    "run_count": run_count,
                }
            )
        return rows

    @staticmethod
    def _item(entry: _Entry, current: str | None = None) -> dict:
        reason = compatibility(entry.project.manifest) if entry.project is not None else None
        problem = None
        if not entry.selectable and entry.report.errors:
            first = entry.report.errors[0]
            problem = f"{first.where}: {first.message}"
        return {
            "id": entry.id,
            "name": entry.name,
            "path": str(entry.folder),
            "builtin": entry.builtin,
            "current": entry.id == current,
            "selectable": entry.selectable,
            "valid": entry.report.ok,
            "read_only": reason is not None,
            "reason": problem or reason,
            "errors": [item.as_dict() for item in entry.report.errors],
            "warnings": [item.as_dict() for item in entry.report.warnings],
        }

    def detail(self, project_id: str) -> dict:
        self.check_changed()
        entry = self._find(project_id)
        with self._lock:
            is_current = entry.id == self._loaded.id
            project = self._loaded if is_current else entry.project
            if is_current:
                entry.report = check_project(project, data_dir=self.cfg.data_dir)
            body = self._item(entry, self._loaded.id)
            body["changed_on_disk"] = self._changed if is_current else False
        if project is None:
            return {**body, "manifest": None, "timelines": {}, "analysers": [], "tests": [], "actions": {}}
        extras = {
            "builtin_analysers": project_view.builtin_analysers(),
            "decode_profile_rows": project_view.decode_profile_rows(project, self.cfg.data_dir),
            "env_set": project_view.env_status(project),
            "files": project_view.file_listing(project),
        }
        manifest = project.manifest.model_dump(mode="json", exclude_none=True)
        selftests = plugins.load_selftest(self.cfg.data_dir, project.id)
        tests = []
        for test in manifest["tests"]:
            sidecar = str(Path(test["file"]).with_suffix(".md")) if test["kind"] == "python" else None
            tests.append({**test, "sidecar_text": _read_text(project, sidecar)})
        return {
            **body,
            "manifest": manifest,
            "timelines": {
                key: value.model_dump(mode="json", exclude_none=True) for key, value in project.timelines.items()
            },
            "analysers": [
                {
                    "name": item.name,
                    "file": item.file,
                    "version": item.version,
                    "has_test": item.has_test,
                    "sidecar": item.sidecar,
                    "sidecar_text": _read_text(project, item.sidecar),
                    "selftest": project_view.selftest_record(
                        selftests.get(item.name), project.files.get(item.file), item.version
                    ),
                }
                for item in project.analysers
            ],
            "tests": tests,
            "actions": manifest["actions"],
            "decode_profiles": project.decode_profile_files,
            "readme": project.readme,
            "content_hash": project.content_hash,
            **extras,
        }

    def doc(self, project_id: str, path: str | None, builtin: str | None) -> str:
        """Rendered Markdown: a built-in analyser's sidecar (`builtin`) or a `.md` inside the project (`path`)."""
        if builtin is not None:
            html = project_view.render_builtin(builtin)
        else:
            entry = self._find(project_id)
            if entry.project is None:
                raise ProjectError("That project cannot be read", 404)
            html = project_view.render_project_doc(entry.project, path or "")
        if html is None:
            raise ProjectError("There is no such Markdown file in the project", 404)
        return html

    def rescan(self, *, keep_current: bool) -> list[dict]:
        """Read the registered folders again (`projects` in the config file, then every project folder) and return
        the list. The current project stays current: a project that no longer loads shows with its problems, it does
        not vanish. With `keep_current` (a run is recording) a rescan that would drop the current project from the
        registry is refused, so nothing changes under the run. When idle and the current project was removed from the
        registry, the default project becomes current."""
        with self._lock:
            projects = self.cfg.projects
            if self.cfg.config_path is not None:
                try:
                    projects = load_config(self.cfg.config_path, data=self.cfg.data_dir).projects
                except ConfigError as error:
                    raise ProjectError(f"Could not read the config file: {error}", 409) from None
            current = self._loaded
            registered = {Path(item).expanduser().resolve() for item in projects}
            if keep_current and not current.builtin and current.dir not in registered:
                raise ProjectError("Stop the current run first: its project was removed from the config")
            self.cfg.projects = projects
            if not current.builtin and current.dir not in registered:
                self.select(DEFAULT_ID)  # idle, and the project was removed: fall back to the default project
            else:
                self._publish()
            return self.list()

    def select(self, project_id: str) -> dict:
        # Callers that must not switch during a run (RecordingController.select_project) hold the recording lock
        # first; the lock order is always recording, then projects.
        with self._lock:
            entry = self._find(project_id)
            if not entry.selectable:
                first = entry.report.errors[0] if entry.report.errors else None
                why = f": {first.where}: {first.message}" if first else ""
                raise ProjectError(f"That project cannot be opened{why}. Run `sdr-workbench validate {entry.folder}`")
            self._loaded = entry.project
            self.usage.touch(entry.id)
            self._changed = False
            try:
                write_json(self._state_file, {"id": entry.id})
            except OSError:
                pass  # the choice only lasts until a restart
            self._publish()
            return self.state_value()

    def refresh_current(self) -> Project:
        """Read the current project's folder again, for a run that is about to start."""
        with self._lock:
            project = self._loaded
            if project.builtin:
                return project
            fresh, problems = read_project(project.dir)
            if fresh is None or problems:
                first = problems[0]
                raise ProjectError(
                    f"The project cannot be loaded now: {first.where}: {first.message}. "
                    f"Run `sdr-workbench validate {project.dir}`"
                )
            if fresh.id != project.id:
                raise ProjectError(f"The project's id changed on disk from {project.id!r} to {fresh.id!r}")
            self._loaded = fresh
            self._changed = False
            self._publish()
            return fresh
