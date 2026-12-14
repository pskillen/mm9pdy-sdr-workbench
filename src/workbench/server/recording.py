import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock, Thread
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from workbench import version
from workbench.config import Config, coerce_frequency
from workbench.live import LiveTail
from workbench.live_detect import KeyupDetector
from workbench.project import compatibility, snapshot
from workbench.server.projects import ProjectError, ProjectManager
from workbench.server.ws import Hub
from workbench.store.disk import OVERHEAD_BYTES, DiskCapError, ensure_room, usage_by_project
from workbench.store.runs import RunRef, RunStore

_GAIN_ZERO = "gain 0 is automatic gain, not 0 dB; the profiling captures clipped 21–27 % of samples this way"
_FALLBACK = "librtlsdr could not be loaded. Using rtl_sdr."
_NO_DIGITAL_AGC = "rtl_sdr does not support digital AGC."
_BUSY = "One run at a time: stop the current run first"
_NO_RUN = "Nothing is recording"
_SAVE_FAILED = "Could not save the recording status. Check the recording disk and try again."
_ARM_SECONDS = 10
_NOT_ARMED = "The dongle did not answer. Check it is plugged in, then try again."


class RunRequest(BaseModel):
    frequency: float | None = None
    gain: Literal["auto"] | Annotated[float, Field(strict=True, ge=0, le=50)] | None = None
    digital_agc: Annotated[bool, Field(strict=True)] | None = None
    ppm: Annotated[int, Field(strict=True, ge=-200, le=200)] | None = None
    sample_rate: Annotated[int, Field(strict=True)] | None = None
    max_s: Annotated[int, Field(strict=True, ge=1, le=3600)] = 3600
    label: Annotated[str, Field(max_length=80)] = ""
    timeline: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")] | None = None

    @field_validator("frequency", mode="before")
    @classmethod
    def frequency_in_hz(cls, value):
        if value is None:
            return None
        try:
            return coerce_frequency(value)
        except (ValueError, OverflowError):
            raise ValueError("Enter a frequency between 500 kHz and 1.7 GHz") from None

    @field_validator("sample_rate")
    @classmethod
    def supported_rate(cls, value):
        if value is not None and not (225001 <= value <= 300000 or 900001 <= value <= 3200000):
            raise ValueError("Choose a sample rate from 225001 to 300000 or 900001 to 3200000")
        return value


class MarkerRequest(BaseModel):
    key: Annotated[str, Field(pattern=r"^[1-9]$")] | None = None
    text: Annotated[str, Field(max_length=80)] | None = None
    nonce: Annotated[str, Field(min_length=1)]
    run: str | None = None


class RecordingError(ValueError):
    pass


@dataclass
class _Active:
    ref: RunRef
    process: subprocess.Popen | None
    source: str
    gain: float | str
    rate: int
    warnings: list[str]
    max_samples: int
    stop_at: float | None = None
    watcher: Thread | None = None
    live: LiveTail | None = None
    marker_labels: dict[str, str] = field(default_factory=dict)
    marker_tags: dict[str, dict] = field(default_factory=dict)
    armed: bool = False  # opened and reading, writing nothing until `begin_window`
    keep_empty: bool = False  # a timeline run keeps its run.json even if no sample was ever written
    abandoned: bool = False  # `start` gave up on it: the watcher must leave it alone
    arming: bool = False  # `start` is still waiting for the dongle: the watcher leaves a dead recorder to it


@dataclass
class _PendingFinish:
    active: _Active
    returncode: int
    stopped: str
    error: str | None
    rec: dict
    changes: dict | None = None


class RecordingController:
    def __init__(
        self,
        cfg: Config,
        hub: Hub,
        *,
        demo: bool,
        demo_iq: Path | None,
        demo_scenario: Path | None = None,
        projects: ProjectManager | None = None,
    ):
        self.cfg = cfg
        self.hub = hub
        self.store = RunStore(cfg.data_dir, cfg.disk_cap_bytes)
        self.source = "demo" if demo else cfg.recorder
        self.demo_iq = demo_iq
        self.demo_scenario = demo_scenario
        self.projects = projects if projects is not None else ProjectManager(cfg, hub, demo=demo)
        self._lock = RLock()
        self._active: _Active | None = None
        self._last: RunRef | None = None
        self._last_live: LiveTail | None = None
        self._pending_finish: _PendingFinish | None = None
        self.on_stopped: Callable[[RunRef], None] | None = None
        # Called with the recording lock held: they must only queue work, never take another lock.
        self.on_ended: Callable[[RunRef, str | None], None] | None = None
        self.on_mark: Callable[[RunRef, dict, dict | None], None] | None = None
        # `(t0) -> {"tags": {...}, "step": uid | None}`: what a key-up that started at `t0` carries.
        self.keyup_context: Callable[[RunRef, float], dict] | None = None

    def startup(self) -> None:
        self.store.root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.store.recover()
        runs = self.store.list()
        if runs:
            last = runs[0]
            self._last = RunRef(last["project"], last["id"], self.store.root / last["project"] / last["id"])
        self._publish("idle")

    def shutdown(self) -> None:
        with self._lock:
            if not self._active:
                if self._pending_finish is not None:
                    self._save_finish()
                return
            watcher = self._request_stop(self._active)
        watcher.join()

    def select_project(self, project_id: str) -> dict:
        """Make a project current unless a run is recording. Takes the recording lock before the projects lock,
        the same order as `start`, so the two can never wait on each other."""
        with self._lock:
            if self._active is not None or self._pending_finish is not None:
                raise ProjectError("Stop the current run before switching project")
            return self.projects.select(project_id)

    def rescan_projects(self) -> list[dict]:
        """Re-read the project registry. Takes the recording lock first (the order `select_project` uses)."""
        with self._lock:
            busy = self._active is not None or self._pending_finish is not None
            return self.projects.rescan(keep_current=busy)

    def _defaults_for(self, project) -> dict:
        """The frequency and dongle settings a run starts with: the config's, overridden by what the project says.
        The built-in default project keeps the config's frequency, which the owner can set."""
        dongle = self.cfg.dongle
        settings = {
            "frequency_hz": self.cfg.default_frequency_hz,
            "gain": dongle.gain_db,
            "digital_agc": dongle.digital_agc,
            "ppm": dongle.ppm,
            "sample_rate": dongle.sample_rate,
            "offset_hz": dongle.offset_hz,
        }
        if project.builtin:
            return settings
        manifest = project.manifest
        settings["frequency_hz"] = float(manifest.frequencies[0].hz)
        block = manifest.dongle
        if block is not None:
            for name, value in (
                ("gain", block.gain_db),
                ("digital_agc", block.digital_agc),
                ("ppm", block.ppm),
                ("sample_rate", block.sample_rate),
                ("offset_hz", block.offset_hz),
            ):
                if value is not None:
                    settings[name] = value
        return settings

    def defaults(self) -> dict:
        settings = self._defaults_for(self.projects.current)
        return {**settings, "gain": "auto" if settings["gain"] == 0 else settings["gain"]}

    def _disk(self, *, for_start=False) -> dict:
        project_dir = self.store.project_dir(self.projects.current_id)
        used = sum(usage_by_project(self.store.root).values())
        cap = self.cfg.disk_cap_bytes
        if for_start:
            ensure_room(OVERHEAD_BYTES + 2, cap=cap, used=used)
        path = next(path for path in (project_dir, self.store.root, self.store.root.parent) if path.is_dir())
        space = os.statvfs(path)
        return {
            "used": used,
            "cap": cap,
            "free": space.f_bavail * space.f_frsize,
        }

    def ensure_shot_room(self, need: int) -> None:
        """Photos live in the run folder, so they count against the disk cap like a recording. Raises `DiskCapError`."""
        disk = self._disk()
        ensure_room(need, cap=disk["cap"], used=disk["used"], free_bytes=disk["free"])

    def _publish(self, state: str, *, active=None, rec=None, error=None, discarded=False) -> None:
        rec = rec or {}
        disk = self._disk()
        rate = active.rate if active else self.cfg.dongle.sample_rate
        room = max(0, min(disk["cap"] - disk["used"], disk["free"]) - OVERHEAD_BYTES)
        samples = rec.get("samples", 0)
        seconds_left = room / (2 * rate)
        if active:
            seconds_left = min(seconds_left, max(0, active.max_samples - samples) / rate)
        self.hub.publish_state(
            "recording",
            {
                "state": state,
                "run": {"project": active.ref.project, "id": active.ref.id} if active and not discarded else None,
                "elapsed_s": rec.get("elapsed_s", 0),
                "bytes": samples * 2,
                "disk": disk,
                "seconds_left": seconds_left,
            },
        )
        source, warnings = self._recorder_details(active, rec)
        gaps = rec.get("gaps", [])
        self.hub.publish_state(
            "recorder",
            {
                "source": source,
                "gain": active.gain if active else self.defaults()["gain"],
                "warnings": warnings,
                "clip_frac_1s": rec.get("clip_frac_1s", 0),
                "gapless": {
                    "ok": not gaps,
                    "count": len(gaps),
                    "missing_s": sum(gap["missing_samples"] for gap in gaps) / rate,
                    "at_s": gaps[-1]["at_s"] if gaps else None,
                },
            },
        )
        self.hub.publish_state("error", {"message": error} if error else None)

    def _recorder_details(self, active: _Active | None, rec: dict) -> tuple[str, list[str]]:
        requested = active.source if active else self.source
        source = rec.get("source", requested)
        warnings = list(active.warnings) if active else []
        if requested == "librtlsdr" and source == "rtl_sdr":
            warnings.append(_FALLBACK)
        if source == "rtl_sdr":
            warnings.append(_NO_DIGITAL_AGC)
        return source, warnings

    def _read_rec(self, ref: RunRef) -> dict | None:
        path = self.store.path(ref, "rec.json")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def start(self, req: RunRequest, timeline_id: str | None = None) -> RunRef:
        """Start a recording. With `timeline_id` the run is a timeline run: its frequency and length ceiling come
        from the timeline, and the recorder starts *armed*: it opens the dongle now (so a busy dongle fails here,
        before any run folder is kept) and writes nothing until `begin_window`. The wait for the dongle happens outside
        the recording lock, so status, markers and Stop stay responsive while it opens."""
        with self._lock:
            ref, active = self._begin(req, timeline_id)
        if active is not None:
            failure = self._await_armed(active)
            with self._lock:
                active.arming = False
                if self._active is not active:
                    return ref  # the watcher already finished this run (a Stop during the start)
                if failure is not None and not active.armed and active.stop_at is not None:
                    failure = None  # stopped while opening: the normal stopped result, not a failed start
                if failure is not None:
                    self._abandon(active, failure)
                    raise RecordingError(failure)
                if not active.armed and active.process.poll() is not None:
                    # A free run that ended while we waited: the watcher stood aside, so finish it here.
                    rc = active.process.wait()
                    self._active = None
                    self.on_exit(active, rc)
        return ref

    def _begin(self, req: RunRequest, timeline_id: str | None):
        """The locked part of `start`. Returns the run and, for a timeline run, the armed recorder to wait for."""
        if self._active is not None:
            raise RecordingError(_BUSY)
        if self._pending_finish is not None and not self._save_finish():
            raise RecordingError(_SAVE_FAILED)
        try:
            project = self.projects.refresh_current()
        except ProjectError as error:
            raise RecordingError(str(error)) from None
        reason = compatibility(project.manifest)
        if reason:
            raise RecordingError(f"This project is read-only: it was {reason}")
        defaults = self._defaults_for(project)
        timeline = None
        if timeline_id is not None:
            timeline = project.timelines.get(timeline_id)
            if timeline is None:
                raise RecordingError(f"This project has no timeline called {timeline_id!r}")
            chosen = next(item for item in project.manifest.frequencies if item.id == timeline.frequency)
            defaults = {**defaults, "frequency_hz": float(chosen.hz)}
        settings = RunRequest.model_validate(
            {
                "frequency": defaults["frequency_hz"],
                "gain": defaults["gain"],
                "digital_agc": defaults["digital_agc"],
                "ppm": defaults["ppm"],
                "sample_rate": defaults["sample_rate"],
                **req.model_dump(exclude_none=True),
            }
        )
        rate = settings.sample_rate
        frequency = settings.frequency
        offset = defaults["offset_hz"]
        tune = round(frequency - offset)
        if not 0 < tune <= 0xFFFFFFFF:
            raise RecordingError("The tuning offset puts the dongle frequency out of range")
        gain = settings.gain
        warnings = []
        if gain == 0:
            gain = "auto"
            warnings.append(_GAIN_ZERO)

        try:
            disk = self._disk(for_start=True)
            ensure_room(OVERHEAD_BYTES + 2, cap=disk["cap"], used=disk["used"], free_bytes=disk["free"])
        except DiskCapError as exc:
            self._publish("error", error=str(exc))
            raise
        except OSError:
            raise RecordingError("Could not check free space on the recording disk") from None
        room = min(disk["cap"] - disk["used"], disk["free"]) - OVERHEAD_BYTES
        max_s = settings.max_s if timeline is None else min(settings.max_s, timeline.recording.max_s)
        max_samples = min(max_s * rate, room // 2)
        recorder_warnings = [*warnings, _NO_DIGITAL_AGC] if self.source == "rtl_sdr" else warnings
        ref = self.store.create(
            project.id,
            "free" if timeline is None else "timeline",
            {
                **({} if timeline is None else {"timeline_id": timeline_id}),
                "label": " ".join(settings.label.splitlines()).strip(),
                "frequency_hz": frequency,
                "tune_hz": tune,
                "dongle": {
                    "gain": gain,
                    "digital_agc": settings.digital_agc,
                    "ppm": settings.ppm,
                    "sample_rate": rate,
                    "offset_hz": offset,
                },
                "recorder": {"source": self.source, "warnings": recorder_warnings},
                "workbench": version.describe(),
                "project_snapshot": snapshot(project),
                "firmware": project.manifest.firmware.model_dump(exclude_none=True)
                if project.manifest.firmware
                else None,
                "project_hash": project.content_hash,
            },
        )
        argv = [
            sys.executable,
            "-I",
            "-m",
            "workbench.recorder",
            "--source",
            self.source,
            "--freq",
            str(tune),
            "--rate",
            str(rate),
            "--gain",
            str(gain),
            "--ppm",
            str(settings.ppm),
            "--dagc",
            "on" if settings.digital_agc else "off",
            "--max-samples",
            str(max_samples),
            "--wait-for-start",
        ]
        if timeline is not None:
            argv.append("--armed")
        if self.source == "demo":
            argv.extend(["--offset", str(offset)])
            if self.demo_iq is not None:
                argv.extend(["--demo-iq", str(self.demo_iq)])
            if self.demo_scenario is not None:
                argv.extend(["--demo-scenario", str(self.demo_scenario)])
        iq = self.store.path(ref, "iq.u8")
        argv.append(str(iq))
        process = None
        try:
            with self.store.path(ref, "rtl.log").open("xb") as log:
                process = subprocess.Popen(
                    argv,
                    start_new_session=True,
                    stdin=subprocess.PIPE,
                    stderr=log,
                )
            with process.stdin:
                self.store.update(
                    ref,
                    recorder={
                        "source": self.source,
                        "warnings": recorder_warnings,
                        "pid": process.pid,
                        "pgid": process.pid,
                    },
                )
                process.stdin.write(b"\x01")
        except OSError:
            if process is not None:
                process.kill()
                process.wait()
            error = "Could not start the recorder"
            self.on_exit(_Active(ref, process, self.source, gain, rate, warnings, max_samples), 1, error=error)
            raise RecordingError(error) from None

        active = _Active(
            ref,
            process,
            self.source,
            gain,
            rate,
            warnings,
            max_samples,
            marker_labels={marker.key: marker.label for marker in project.manifest.markers},
            marker_tags={marker.key: dict(marker.tags) for marker in project.manifest.markers if marker.tags},
            armed=timeline is not None,
            arming=True,
            keep_empty=timeline is not None,
        )
        self._active = active
        self.projects.usage.touch(project.id)
        try:
            active.live = LiveTail(
                iq,
                rate,
                offset,
                self.hub,
                KeyupDetector(),
                lambda: self.store.read(ref)["marks"],
                lambda t0: self.keyup_context(ref, t0) if self.keyup_context else {},
            )
            active.live.start(f"{ref.project}/{ref.id}")
            active.watcher = Thread(target=self._watch, args=(active,), name="recorder-watcher", daemon=True)
            active.watcher.start()
        except (RuntimeError, OSError):
            # Nothing is watching the child yet, so stop and reap it before giving up.
            self._signal(active, signal.SIGKILL)
            process.wait()
            self._active = None
            error = "Could not start the recorder"
            self.on_exit(active, 1, error=error)
            raise RecordingError(error) from None
        self._publish("starting", active=active)
        return ref, active

    def _await_armed(self, active: _Active) -> str | None:
        """Wait until the recorder says it is reading the dongle (a timeline run: armed; a free run: its first
        buffer). Returns why not, in plain words, so a busy dongle fails the start for both kinds."""
        deadline = time.monotonic() + _ARM_SECONDS
        ready = ("armed",) if active.armed else ("armed", "recording", "stopped")  # a very short run may be done
        while time.monotonic() < deadline:
            rec = self._read_rec(active.ref)
            if rec and rec.get("state") in ready:
                return None
            if active.process.poll() is not None:
                rec = self._read_rec(active.ref) or {}
                return rec.get("error") or "The recorder stopped before it started"
            time.sleep(0.02)
        return _NOT_ARMED if active.armed else None  # a slow free run is let through, as before

    def _abandon(self, active: _Active, why: str) -> None:
        """A start that failed after the folder was made: stop everything and leave no run folder. A recorder the
        owner stopped while it was opening is finished the normal way instead (and its short record is kept)."""
        if active.stop_at is not None:
            rc = active.process.wait()
            self._active = None
            self.on_exit(active, rc)
            return
        active.abandoned = True
        self._signal(active, signal.SIGKILL)
        active.process.wait()
        self._active = None
        if active.live is not None:
            active.live.stop(0)
        with suppress(OSError):
            self.store.discard(active.ref)
        self._publish("error", error=why)

    def capture_time(self) -> float | None:
        """Seconds on the capture clock now (the clock marks and key-ups use), None until samples are being kept."""
        with self._lock:
            active = self._active
            rec = self._read_rec(active.ref) if active else None
            first = rec.get("first_buffer_unix") if rec else None
            if first is None:
                return None
            return max(0.0, time.time() - first + (rec.get("first_buffer_samples") or 0) / active.rate)

    def begin_window(self) -> bool:
        """Tell an armed recorder to start keeping samples. False when there is no armed recorder."""
        with self._lock:
            active = self._active
            if active is None or not active.armed or active.stop_at is not None:
                return False
            try:
                os.kill(active.process.pid, signal.SIGUSR1)  # the recorder only: never its rtl_sdr child
            except ProcessLookupError:
                return False
            active.armed = False
            return True

    @staticmethod
    def _signal(active: _Active, sig: signal.Signals) -> None:
        try:
            os.killpg(active.process.pid, sig)
        except ProcessLookupError:
            pass

    def _request_stop(self, active: _Active) -> Thread:
        if active.stop_at is None:
            active.stop_at = time.monotonic()
            self._signal(active, signal.SIGTERM)
            self._publish("stopping", active=active, rec=self._read_rec(active.ref))
        return active.watcher

    def stop(self) -> None:
        with self._lock:
            if self._active is None:
                if self._pending_finish is None:
                    raise RecordingError(_NO_RUN)
                if self._save_finish():
                    return
                raise RecordingError(_SAVE_FAILED)
            watcher = self._request_stop(self._active)
        watcher.join()

    def _watch(self, active: _Active) -> None:
        error = None
        try:
            while True:
                try:
                    rc = active.process.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    with self._lock:
                        if active.abandoned:
                            return
                        rec = self._read_rec(active.ref)
                        if active.stop_at is not None:
                            if time.monotonic() - active.stop_at >= 5:
                                self._signal(active, signal.SIGKILL)
                            state = "stopping"
                        else:
                            state = "recording" if rec and rec["first_buffer_unix"] is not None else "starting"
                        self._publish(state, active=active, rec=rec)
        except (OSError, ValueError):
            self._signal(active, signal.SIGKILL)
            rc = active.process.wait()
            error = "Could not read the recording status"

        with self._lock:
            if active.abandoned or active.arming or self._active is not active:
                return
            try:
                if rc != 0:
                    self._signal(active, signal.SIGKILL)
                self.on_exit(active, rc, error=error)
            finally:
                self._active = None

    def on_exit(self, active: _Active, returncode: int, *, error=None) -> None:
        if active.live is not None:
            # The child has exited, so the capture size is final.
            try:
                nbytes = self.store.path(active.ref, "iq.u8").stat().st_size
            except OSError:
                nbytes = 0
            active.live.stop(nbytes)
        try:
            rec = self._read_rec(active.ref) or {}
        except (OSError, ValueError):
            rec = {}
            error = error or "Could not read the recording counters"
        self._pending_finish = _PendingFinish(
            active, returncode, datetime.now(UTC).isoformat(), error or rec.get("error"), rec
        )
        self._save_finish()

    def _save_finish(self) -> bool:
        pending = self._pending_finish
        active, rec = pending.active, pending.rec
        ref = active.ref
        try:
            if pending.changes is None:
                iq = self.store.path(ref, "iq.u8")
                nbytes = iq.stat().st_size if iq.is_file() else 0
                if not pending.error and pending.returncode != 0:
                    if pending.returncode == -signal.SIGKILL and active.stop_at is not None:
                        pending.error = "The recorder could not stop cleanly"
                    elif pending.returncode != -signal.SIGTERM or active.stop_at is None or nbytes:
                        pending.error = "The recorder stopped unexpectedly"
                source, warnings = self._recorder_details(active, rec)
                recorder = {"source": source, "warnings": warnings}
                if active.process is not None:
                    recorder.update(pid=active.process.pid, pgid=active.process.pid)
                pending.changes = {
                    "state": "error" if pending.error else "stopped",
                    "error": pending.error,
                    "stopped": pending.stopped,
                    "bytes": nbytes,
                    "recorder": recorder,
                    "seconds": nbytes // 2 / active.rate,
                    "samples": nbytes // 2,
                    "expected_samples": rec.get("expected_samples", 0),
                    "gaps": rec.get("gaps", []),
                    "clip_frac": rec.get("clip_samples", 0) / nbytes if nbytes else 0,
                }
            discarded = pending.changes["bytes"] == 0 and not active.keep_empty
            if discarded:
                self.store.discard(ref)
            else:
                self.store.finish(ref, pending.error, pending.changes["bytes"], details=pending.changes)
        except (OSError, ValueError):
            self._publish("error", active=active, rec=rec, error=_SAVE_FAILED)
            return False

        self._pending_finish = None
        if not discarded:
            self._last = ref
            self._last_live = active.live
            if self.on_stopped is not None and pending.changes["bytes"] > 0:
                with suppress(Exception):  # analysis problems must not fail the stop
                    self.on_stopped(ref)
        error = pending.error
        if self.on_ended is not None:
            with suppress(Exception):
                self.on_ended(ref, error)
        self._publish(
            "error" if error else "idle",
            active=active if error else None,
            rec=rec if error else None,
            error=error,
            discarded=discarded,
        )
        return True

    def current(self) -> dict | None:
        with self._lock:
            if self._pending_finish is not None:
                pending = self._pending_finish
                return {**self.store.read(pending.active.ref), **(pending.changes or {}), "rec": pending.rec}
            ref = self._active.ref if self._active else self._last
            if ref is None:
                return None
            return {**self.store.read(ref), "rec": self._read_rec(ref)}

    def library_changed(self) -> None:
        """After runs were deleted: point "the last run" at the newest one left."""
        with self._lock:
            if self._active is not None or self._pending_finish is not None:
                return
            if self._last is not None and not self._last.dir.is_dir():
                runs = self.store.list()
                self._last = (
                    RunRef(runs[0]["project"], runs[0]["id"], self.store.root / runs[0]["project"] / runs[0]["id"])
                    if runs
                    else None
                )
                self._last_live = None

    def current_ref(self) -> RunRef | None:
        with self._lock:
            if self._pending_finish is not None:
                return self._pending_finish.active.ref
            return self._active.ref if self._active else self._last

    def is_recording(self, ref: RunRef) -> bool:
        with self._lock:
            return self._active is not None and self._active.ref == ref

    def live_keyups(self, run: str | None = None) -> list[dict]:
        with self._lock:
            active = self._active or (self._pending_finish.active if self._pending_finish else None)
            ref = active.ref if active else self._last
            if run is not None and (ref is None or run != f"{ref.project}/{ref.id}"):
                return []
            live = active.live if active else self._last_live
            return live.keyups() if live else []

    def live_on_air(self, run: str | None = None) -> bool:
        """Whether the live detector has a key-up open now (the radio is keyed) for the recording `run`."""
        with self._lock:
            active = self._active
            if active is None or active.live is None:
                return False
            if run is not None and run != f"{active.ref.project}/{active.ref.id}":
                return False
            return active.live.keyed()

    def add_mark(self, req: MarkerRequest) -> dict:
        with self._lock:
            active = self._active
            ref = active.ref if active else self._last
            if req.run is not None and (ref is None or req.run != f"{ref.project}/{ref.id}"):
                raise RecordingError("That recording has ended")
            if ref is not None:
                for mark in self.store.read(ref)["marks"]:
                    if mark["nonce"] == req.nonce:
                        return mark
            if active is None:
                raise RecordingError(_NO_RUN)
            rec = self._read_rec(active.ref)
            first = rec["first_buffer_unix"] if rec else None
            if first is None:
                raise RecordingError("Wait for the recorder to receive samples before adding a marker")
            label = req.text or active.marker_labels.get(req.key) or (f"Marker {req.key}" if req.key else "Marker")
            # first_buffer_unix is when the first buffer arrived, after its samples were taken, so the
            # capture clock was already that buffer's duration old. Key-ups use this same sample clock.
            lead = (rec.get("first_buffer_samples") or 0) / active.rate
            mark = self.store.add_mark(
                active.ref,
                {"t": max(0, time.time() - first + lead), "key": req.key, "label": label, "nonce": req.nonce},
            )
            if self.on_mark is not None:
                with suppress(Exception):
                    self.on_mark(active.ref, mark, active.marker_tags.get(req.key) if req.key else None)
            return mark
