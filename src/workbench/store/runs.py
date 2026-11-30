import json
import os
import re
import shutil
import signal
import stat
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from workbench.analysis.verdicts import run_verdict_view
from workbench.run.record import interrupt_steps
from workbench.store.paths import PathError, inside

SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")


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


def _recorder_matches(pid: int, iq: Path) -> bool:
    try:
        # A recorder starts a new session with its PID as the process group ID.
        if os.getpgid(pid) != pid or os.getsid(pid) != pid:
            return False
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().rstrip(b"\0").split(b"\0")
    except (OSError, OverflowError):
        return False
    return argv[1:5] == [b"-I", b"-m", b"workbench.recorder", b"--source"] and argv[-1] == os.fsencode(iq)


def _stop_orphan(record: dict, iq: Path) -> None:
    recorder = record.get("recorder", {})
    if not isinstance(recorder, dict):
        return
    pid = recorder.get("pid")
    if type(pid) is not int or pid <= 1 or recorder.get("pgid") != pid or not _recorder_matches(pid, iq):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
        deadline = time.monotonic() + 0.5
        while _recorder_matches(pid, iq):
            if time.monotonic() >= deadline:
                os.killpg(pid, signal.SIGKILL)
                deadline = time.monotonic() + 0.5
                while _recorder_matches(pid, iq):
                    if time.monotonic() >= deadline:
                        raise OSError("Could not stop the previous recorder")
                    time.sleep(0.025)
                return
            time.sleep(0.025)
    except ProcessLookupError:
        pass


def _action_matches(pgid: int, argv: list) -> bool:
    """Whether process group `pgid` is still the command a run recorded: its own session leader, with that argv."""
    try:
        if os.getpgid(pgid) != pgid or os.getsid(pgid) != pgid:
            return False
        found = Path(f"/proc/{pgid}/cmdline").read_bytes().rstrip(b"\0").split(b"\0")
    except (OSError, OverflowError):
        return False
    return found == [os.fsencode(item) for item in argv]


def _stop_action_orphan(action: dict) -> bool:
    """Kill an action command a dead server left running (SIGTERM, then SIGKILL), if it is still the one recorded."""
    pgid, argv = action.get("pgid"), action.get("argv")
    if type(pgid) is not int or pgid <= 1 or not isinstance(argv, list) or not _action_matches(pgid, argv):
        return False
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True
        deadline = time.monotonic() + 1.0
        while _action_matches(pgid, argv) and time.monotonic() < deadline:
            time.sleep(0.025)
        if not _action_matches(pgid, argv):
            return True
    return True


def runs_root(data_dir: Path) -> Path:
    """The folder that holds every run: `<data>/runs`. The store and the server state both read it from here."""
    return inside(data_dir, Path("runs"))


class RunStore:
    def __init__(self, data_dir: Path, disk_cap_bytes: int):
        self.root = runs_root(data_dir)
        self.disk_cap_bytes = disk_cap_bytes
        self._lock = RLock()
        self._keyup_counts: dict[tuple[str, str, int], int | None] = {}

    def project_dir(self, project_id: str) -> Path:
        if not SLUG.fullmatch(project_id):
            raise PathError("Invalid project ID")
        return inside(self.root.parent, Path("runs") / project_id)

    def _dir(self, ref: RunRef) -> Path:
        if not SLUG.fullmatch(ref.project) or not SLUG.fullmatch(ref.id):
            raise PathError("Invalid project or run ID")
        folder = inside(self.root.parent, Path("runs") / ref.project / ref.id)
        if folder != ref.dir:
            raise PathError("Run folder does not match its ID")
        return folder

    def ref(self, project_id: str, run_id: str) -> RunRef | None:
        """The run's reference when its folder exists, else None. Raises PathError for a bad ID."""
        if not SLUG.fullmatch(project_id) or not SLUG.fullmatch(run_id):
            raise PathError("Invalid project or run ID")
        folder = inside(self.root.parent, Path("runs") / project_id / run_id)
        if folder.is_symlink() or not folder.is_dir():
            return None
        return RunRef(project_id, run_id, folder)

    def path(self, ref: RunRef, name: str) -> Path:
        return inside(self._dir(ref), Path(name))

    def create(self, project_id: str, kind: str, fields: dict) -> RunRef:
        slug = "free" if kind == "free" else fields["timeline_id"]
        if not SLUG.fullmatch(project_id) or not SLUG.fullmatch(slug):
            raise PathError("Invalid project or timeline ID")
        now = datetime.now(UTC)
        base = f"{now:%Y%m%d-%H%M%S}-{slug}"
        with self._lock:
            for index in range(0x10000):
                run_id = f"{base}-{index:04x}" if index else base
                folder = inside(self.root.parent, Path("runs") / project_id / run_id)
                folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    folder.mkdir(mode=0o700)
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

    def modify(self, ref: RunRef, change: Callable[[dict], None]) -> dict:
        """Read `run.json`, let `change` edit it in place and write it back, all under the store's lock, so two
        writers of different keys never lose each other's edit."""
        with self._lock:
            record = self.read(ref)
            change(record)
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

    def finish(self, ref: RunRef, error: str | None, nbytes: int, *, details: dict | None = None) -> dict:
        with self._lock:
            iq = self.path(ref, "iq.u8")
            if iq.is_file():
                iq.chmod(0o444)
            terminal = {
                "state": "error" if error else "stopped",
                "error": error,
                "bytes": nbytes,
                "stopped": datetime.now(UTC).isoformat(),
                **(details or {}),
            }
            return self.update(ref, **terminal)

    def discard(self, ref: RunRef) -> None:
        with self._lock:
            folder = self._dir(ref)
            with suppress(FileNotFoundError):
                shutil.rmtree(folder)
            with suppress(OSError):
                folder.parent.rmdir()  # the project's runs folder goes too when this was its only run

    def _entries(self, project_id: str | None):
        root = inside(self.root.parent, Path("runs"))
        if not root.is_dir():
            return
        for project in root.iterdir():
            if project_id is not None and project.name != project_id:
                continue
            if project.is_symlink() or not project.is_dir() or not SLUG.fullmatch(project.name):
                continue
            for folder in project.iterdir():
                if folder.is_symlink() or not folder.is_dir() or not SLUG.fullmatch(folder.name):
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

    def _keyups(self, ref: RunRef, rev) -> int | None:
        """The key-up count of a run's current revision. A revision never changes, so each count is read once."""
        if type(rev) is not int:
            return None
        key = (ref.project, ref.id, rev)
        if key not in self._keyup_counts:
            try:
                path = inside(self._dir(ref), Path("analysis") / f"rev-{rev}" / "summary.json")
                rows = json.loads(path.read_text(encoding="utf-8")).get("keyups")
                self._keyup_counts[key] = len(rows) if isinstance(rows, list) else None
            except (OSError, ValueError, AttributeError, PathError):
                return None
        return self._keyup_counts[key]

    def summary(self, ref: RunRef, record: dict) -> dict:
        """One row of the library: the run's own fields, never its results."""
        analysis = record.get("analysis")
        analysis = analysis if isinstance(analysis, dict) else {}
        rev = analysis.get("current_rev")
        return {
            "project": ref.project,
            "id": ref.id,
            "kind": record.get("kind"),
            "project_name": _project_name(record, ref),
            "timeline": _timeline_summary(record),
            "label": record.get("label") or "",
            "notes": record.get("notes") or "",
            "state": record.get("state"),
            "error": record.get("error"),
            "started": record.get("started"),
            "stopped": record.get("stopped"),
            "seconds": record.get("seconds") or 0,
            "bytes": record.get("bytes") or 0,
            "disk_bytes": folder_bytes(ref.dir),
            "frequency_hz": record.get("frequency_hz"),
            "keyups": self._keyups(ref, rev),
            "current_rev": rev if type(rev) is int else None,
            "provisional": bool(analysis.get("provisional")),
            "verdict": _verdict_summary(record),
        }

    def search(self, project_id: str | None = None, q: str | None = None) -> list[dict]:
        """Run summaries, newest first. Every word of `q` must appear in the label, notes, id or frequency."""
        words = (q or "").lower().split()
        with self._lock:
            entries = [
                (ref, record)
                for ref, record in self._entries(project_id)
                if all(
                    word
                    in " ".join(
                        (
                            record.get("label") or "",
                            record.get("notes") or "",
                            ref.id,
                            _frequency_text(record.get("frequency_hz")),
                        )
                    ).lower()
                    for word in words
                )
            ]
            entries.sort(key=lambda item: (item[1].get("started", ""), item[0].id), reverse=True)
            return [self.summary(ref, record) for ref, record in entries]

    def delete(self, ref: RunRef) -> None:
        """Remove a run's folder. A run that is still recording cannot be deleted."""
        with self._lock:
            if self.read(ref).get("state") == "recording":
                raise RunBusyError("This run is still recording. Stop it before deleting it.")
            shutil.rmtree(self._dir(ref))
            self._keyup_counts = {key: n for key, n in self._keyup_counts.items() if key[:2] != (ref.project, ref.id)}

    def clear(self, project_id: str | None = None) -> list[RunRef]:
        """Delete every run (of one project, or all). Refuses when any of them is still recording."""
        with self._lock:
            entries = list(self._entries(project_id))
            if any(record.get("state") == "recording" for _, record in entries):
                raise RunBusyError("A run is still recording. Stop it before clearing the library.")
            for ref, _ in entries:
                self.delete(ref)
            return [ref for ref, _ in entries]

    def _stop_action_orphans(self, ref: RunRef, record: dict) -> dict:
        """A command still marked running belongs to a server that is gone: stop it if it lives, and say `interrupted`."""
        steps = record.get("steps")
        running = [
            item
            for item in steps or []
            if isinstance(item, dict)
            and isinstance(item.get("action"), dict)
            and item["action"].get("status") == "running"
        ]
        if not running:
            return record
        reason = "The workbench stopped while this was running"
        for item in running:
            _stop_action_orphan(item["action"])
            item["action"].pop("pgid", None)
            item["action"].update(status="interrupted", message=reason)
        interrupt_steps(record, reason)
        return self.update(ref, steps=steps)

    def _abandon_drafts(self, ref: RunRef, record: dict) -> dict:
        """A screen draft still open belongs to a server that is gone: close it, keeping its photos."""
        from workbench.run.screens import abandon_open  # the draft module writes through this one

        closed = abandon_open(self.path(ref, "inputs"))
        if not closed:
            return record
        return self.update(ref, screen_drafts=[*(record.get("screen_drafts") or []), *closed])

    def recover(self) -> None:
        with self._lock:
            for ref, record in self._entries(None):
                record = self._stop_action_orphans(ref, record)
                record = self._abandon_drafts(ref, record)
                if record.get("state") != "recording":
                    continue
                iq = self.path(ref, "iq.u8")
                _stop_orphan(record, iq)
                nbytes = 0
                if iq.is_file():
                    iq.chmod(0o444)
                    nbytes = iq.stat().st_size
                rate = record.get("dongle", {}).get("sample_rate")
                steps = record.get("steps")
                if isinstance(steps, list):  # a timeline run: its active step stopped with it
                    interrupt_steps(record, "The workbench stopped while this run was active")
                    changes = {"steps": steps}
                else:
                    changes = {}
                self.update(
                    ref,
                    **changes,
                    state="interrupted",
                    error="Recording was interrupted when the workbench stopped.",
                    stopped=datetime.now(UTC).isoformat(),
                    bytes=nbytes,
                    samples=nbytes // 2,
                    seconds=nbytes // 2 / rate if rate else 0,
                )


class RunBusyError(ValueError):
    """A run cannot be deleted or cleared while it records or is being analysed."""


def _frequency_text(hz) -> str:
    return f"{hz / 1e6:.3f} MHz {int(hz)} Hz" if isinstance(hz, int | float) and hz > 0 else ""


def folder_bytes(folder: Path) -> int:
    """Disk used by one run folder: regular files only, never following a link."""
    total = 0
    for directory, _, files in os.walk(folder):
        for name in files:
            try:
                info = (Path(directory) / name).lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def _project_name(record: dict, ref: RunRef) -> str:
    """The project's name as the run recorded it, or its id when the run has no snapshot."""
    snapshot = record.get("project_snapshot")
    manifest = snapshot.get("manifest") if isinstance(snapshot, dict) else None
    name = manifest.get("name") if isinstance(manifest, dict) else None
    return name if isinstance(name, str) and name else ref.project


def _timeline_summary(record: dict) -> dict | None:
    """`{id, name}` of the timeline a guided run followed; None for a free run."""
    timeline = record.get("timeline")
    if isinstance(timeline, dict) and isinstance(timeline.get("id"), str) and isinstance(timeline.get("name"), str):
        return {"id": timeline["id"], "name": timeline["name"]}
    return {"id": None, "name": None} if record.get("kind") == "timeline" else None


def _verdict_summary(record: dict) -> dict | None:
    """The run's verdict as a list shows it: `{status, source, reason, set_by_you}` (the owner's override when there
    is one, else an abort, else the tests' computed verdict), or None before any tests have run."""
    stored = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
    view = run_verdict_view(stored.get("computed"), stored)
    if view["status"] is None:
        return None
    shown = view["override"] or view["computed"] or {}
    return {
        "status": view["status"],
        "source": "you" if view["set_by_you"] else shown.get("source"),
        "reason": shown.get("note") if view["set_by_you"] else shown.get("reason"),
        "set_by_you": view["set_by_you"],
    }
