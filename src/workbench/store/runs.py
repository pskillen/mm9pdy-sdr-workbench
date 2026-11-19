import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from workbench.store.paths import PathError, inside

_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")


def write_json(path: Path, body: dict) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}-", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(body, file, indent=2)
            file.write("\n")
            file.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class RunRef:
    project: str
    id: str
    dir: Path


class RunStore:
    def __init__(self, data_dir: Path, disk_cap_bytes: int):
        self.root = inside(data_dir, Path("runs"))
        self.disk_cap_bytes = disk_cap_bytes
        self._lock = RLock()

    def _dir(self, ref: RunRef) -> Path:
        if not _SLUG.fullmatch(ref.project) or not _SLUG.fullmatch(ref.id):
            raise PathError("Invalid project or run ID")
        folder = inside(self.root.parent, Path("runs") / ref.project / ref.id)
        if folder != ref.dir:
            raise PathError("Run folder does not match its ID")
        return folder

    def path(self, ref: RunRef, name: str) -> Path:
        return inside(self._dir(ref), Path(name))

    def create(self, project_id: str, kind: str, fields: dict) -> RunRef:
        slug = "free" if kind == "free" else fields["timeline_id"]
        if not _SLUG.fullmatch(project_id) or not _SLUG.fullmatch(slug):
            raise PathError("Invalid project or timeline ID")
        now = datetime.now(UTC)
        base = f"{now:%Y%m%d-%H%M%S}-{slug}"
        with self._lock:
            for index in range(0x10000):
                run_id = f"{base}-{index:04x}" if index else base
                folder = inside(self.root.parent, Path("runs") / project_id / run_id)
                try:
                    folder.mkdir(mode=0o700, parents=True)
                except FileExistsError:
                    continue
                break
            else:
                raise FileExistsError("Too many runs started in the same second")
            ref = RunRef(project_id, run_id, folder)
            try:
                (folder / "results").mkdir()
                write_json(
                    folder / "run.json",
                    {
                        "label": "",
                        "notes": "",
                        "frequency_hz": None,
                        "tune_hz": None,
                        "dongle": {},
                        "recorder": {},
                        "workbench": {},
                        **fields,
                        "schema": 1,
                        "id": run_id,
                        "project": project_id,
                        "kind": kind,
                        "state": "recording",
                        "started": now.isoformat(),
                        "stopped": None,
                        "marks": [],
                        "error": None,
                        "bytes": 0,
                        "seconds": 0,
                        "samples": 0,
                        "expected_samples": 0,
                        "gaps": [],
                        "clip_frac": 0,
                    },
                )
            except BaseException:
                self.discard(ref)
                raise
            return ref

    def read(self, ref: RunRef) -> dict:
        path = self.path(ref, "run.json")
        return json.loads(path.read_text(encoding="utf-8"))

    def update(self, ref: RunRef, **changes) -> dict:
        with self._lock:
            record = {**self.read(ref), **changes}
            write_json(self.path(ref, "run.json"), record)
            return record

    def add_mark(self, ref: RunRef, mark: dict) -> dict:
        with self._lock:
            marks = self.read(ref)["marks"]
            for existing in marks:
                if existing["nonce"] == mark["nonce"]:
                    return existing
            self.update(ref, marks=[*marks, mark])
            return mark

    def finish(self, ref: RunRef, error: str | None, nbytes: int) -> dict:
        with self._lock:
            iq = self.path(ref, "iq.u8")
            if iq.is_file():
                iq.chmod(0o444)
            return self.update(
                ref,
                state="error" if error else "stopped",
                error=error,
                bytes=nbytes,
                stopped=datetime.now(UTC).isoformat(),
            )

    def discard(self, ref: RunRef) -> None:
        with self._lock:
            folder = self._dir(ref)
            shutil.rmtree(folder)

    def _entries(self, project_id: str | None):
        root = inside(self.root.parent, Path("runs"))
        if not root.is_dir():
            return
        for project in root.iterdir():
            if project_id is not None and project.name != project_id:
                continue
            if project.is_symlink() or not project.is_dir() or not _SLUG.fullmatch(project.name):
                continue
            for folder in project.iterdir():
                if folder.is_symlink() or not folder.is_dir() or not _SLUG.fullmatch(folder.name):
                    continue
                ref = RunRef(project.name, folder.name, folder)
                try:
                    record = self.read(ref)
                except (OSError, ValueError):
                    continue
                if isinstance(record, dict) and record.get("project") == ref.project and record.get("id") == ref.id:
                    yield ref, record

    def list(self, project_id: str | None = None) -> list[dict]:
        with self._lock:
            return sorted(
                (record for _, record in self._entries(project_id)),
                key=lambda record: (record.get("started", ""), record.get("id", "")),
                reverse=True,
            )

    def recover(self) -> None:
        with self._lock:
            for ref, record in self._entries(None):
                if record.get("state") != "recording":
                    continue
                nbytes = 0
                try:
                    iq = self.path(ref, "iq.u8")
                    if iq.is_file():
                        nbytes = iq.stat().st_size
                        iq.chmod(0o444)
                except (OSError, PathError):
                    pass
                rate = record.get("dongle", {}).get("sample_rate")
                self.update(
                    ref,
                    state="interrupted",
                    error="Recording was interrupted when the workbench stopped.",
                    stopped=datetime.now(UTC).isoformat(),
                    bytes=nbytes,
                    samples=nbytes // 2,
                    seconds=nbytes // 2 / rate if rate else 0,
                )
