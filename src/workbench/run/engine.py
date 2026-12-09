"""The run engine: a project's timeline driven from the server, one step at a time.

All run state lives here and in the run's `run.json`; a browser only shows it and sends commands. Every command
names the step it is for (`uid`), so a second browser pressing the same button, or a page that has not caught up,
gets a refusal instead of moving the run twice. See docs/features/timelines/README.md.

Locking: one lock (`_lock`) guards the run. The engine calls the recorder with that lock held, so the recorder must
never call back into it with its own lock held: it only queues work (`recording_ended`, `mark_added`), which the
ticker thread (or `tick()`) takes up. A key-up asking what applied when it started reads an immutable snapshot with
no lock at all, so a live thread can never wait on a command that is waiting on it.
"""

from __future__ import annotations

import json
import os
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, RLock, Thread

from workbench.actions import (
    PLACEHOLDER,
    ResolveContext,
    TemplateError,
    child_env,
    default_timeout,
    fill_argument,
    resolve,
    secrets_of,
)
from workbench.project.schema import Action, ScreenPreset, Timeline
from workbench.project.validate import check_project
from workbench.reader import OffReader
from workbench.run import record as keys
from workbench.run.screens import Draft
from workbench.run.shots import ShotsMixin, screen_fields
from workbench.run.steps import ADVANCE, CHANGED, REGISTRY, StepError, fill
from workbench.run.tags import TagState, tags_at
from workbench.screen_presets import PresetError, resolve_preset
from workbench.server.action_lane import Job, LaneBusy
from workbench.store.runs import RunRef, RunStore

_NO_STEP = "That step is not active"
_REASON_LIMIT = 200
_UP_NEXT = 3
_SCAN_RUNS = 20
_NOTE_LIMIT = 200


class RunError(ValueError):
    """A request the engine cannot do. The message is in plain words; `status` is the HTTP code."""

    def __init__(
        self,
        message: str,
        status: int = 409,
        fields: dict | None = None,
        *,
        stale: bool = False,
        extra: dict | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.fields = fields or {}
        self.extra = extra or {}  # more keys for the JSON answer (`kept`, `row`)
        self.stale = stale  # the press was for a step that is no longer the active one


@dataclass
class _Run:
    ref: RunRef
    timeline_id: str
    timeline: Timeline
    firmware: str
    steps: list[dict]
    tags: TagState = field(default_factory=TagState)
    inputs: list[dict] = field(default_factory=list)
    superseded: list[dict] = field(default_factory=list)
    restored: list[float] = field(default_factory=list)
    drafts: dict[tuple[str, str], Draft] = field(default_factory=dict)  # (step uid, field) -> its screens
    presets: dict[str, ScreenPreset] = field(default_factory=dict)  # screen ref -> the preset the run started with
    screen_drafts: list[dict] = field(default_factory=list)  # closed drafts that had shots
    screen_orphans: list[dict] = field(default_factory=list)  # photos that arrived for a finished step
    index: int = 0
    cur: dict | None = None
    attempts: dict[str, int] = field(default_factory=dict)
    actions: dict[str, Action] = field(default_factory=dict)  # the snapshot's allow-list
    declared: dict[str, list] = field(default_factory=dict)  # tag name -> its declared values
    project_dir: str = ""
    window: str = "before"  # before | recording | after
    t_end: float | None = None
    stop_at: float | None = None
    phase: str = "running"  # running | finishing | ended
    ended: dict | None = None

    def step(self, step_id: str):
        return next(item for item in self.timeline.steps if item.id == step_id)


def _iso(wall: float) -> str:
    return datetime.fromtimestamp(wall, UTC).isoformat()


class RunEngine(ShotsMixin):
    def __init__(
        self,
        recorder,
        hub,
        store: RunStore,
        analysis=None,
        *,
        clock: Callable[[], float] = time.time,
        ticker: bool = True,
        tick_s: float = 0.1,
        lane=None,
        env: dict | None = None,
        reader=None,
        reader_lane=None,
    ):
        self.recorder = recorder
        self.hub = hub
        self.store = store
        self.analysis = analysis
        self.clock = clock
        self._ticker = ticker
        self._tick_s = tick_s
        self._lock = RLock()
        self._run: _Run | None = None
        self._events: deque[tuple] = deque()
        self._bind: tuple[RunRef | None, tuple, tuple] = (None, (), ())
        self._device = ""
        self._durations: dict[tuple[str, str], dict[str, float]] = {}  # (project, timeline) -> step id -> last seconds
        self.lane = lane  # the action lane; without one a check or action step cannot run
        self.env = dict(os.environ if env is None else env)  # read once: the values secrets are taken from
        self.reader = reader if reader is not None else OffReader()  # reads the photos of a screen log
        self.reader_lane = reader_lane  # where a read is queued; without one a photo stays unread
        self._stop = Event()
        self._thread: Thread | None = None

    # -- lifecycle --

    def startup(self) -> None:
        self._publish()
        if self._ticker:
            self._thread = Thread(target=self._loop, name="run-engine", daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        with self._lock:
            run = self._run
            if run is not None and run.phase != "ended":
                self._end(run, "interrupted", reason="The workbench was stopped", interrupt=True)

    def _loop(self) -> None:
        while not self._stop.wait(self._tick_s):
            with suppress(Exception):  # one bad tick must never stop the engine
                self.tick()

    # -- hooks the recorder calls with its own lock held: queue only --

    def recording_ended(self, ref: RunRef, error: str | None) -> None:
        self._events.append(("ended", ref, error))

    def mark_added(self, ref: RunRef, mark: dict, tags: dict | None) -> None:
        if tags:
            self._events.append(("mark", ref, mark, tags))

    def keyup_context(self, ref: RunRef, t0: float) -> dict:
        """What a key-up that started at `t0` carries: the tags then and the step then. Takes no lock."""
        bound, timeline, starts = self._bind
        if bound != ref:
            return {}
        step = None
        for t_start, uid in starts:
            if t_start <= t0:
                step = uid
        return {"tags": tags_at(timeline, t0), "step": step}

    # -- time --

    def now(self) -> float:
        return self.clock()

    def _t(self, run: _Run) -> float | None:
        """Now on the capture clock: null before recording, the frozen end after it."""
        if run.window == "before":
            return None
        if run.window == "after":
            return run.t_end
        found = self.recorder.capture_time()
        return 0.0 if found is None else found

    # -- starting --

    def start(self, req, timeline_id: str):
        with self._lock:
            if self._run is not None and self._run.phase != "ended":
                raise RunError("One run at a time: stop the current run first")
            project = self.recorder.projects.refresh_current()
            timeline = project.timelines.get(timeline_id)
            if timeline is None:
                raise RunError(f"This project has no timeline called {timeline_id!r}", 404)
            problems = check_project(project).errors
            if problems:  # an edited project that no longer validates must not run commands
                first = problems[0]
                more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
                raise RunError(f"This project has a problem: {first.message} in {first.where}{more}. Fix it first.")
            ref = self.recorder.start(req, timeline_id)
            # What the run really holds is its own snapshot, not what the folder says a moment later.
            try:
                snap = self.store.read(ref)["project_snapshot"]
                timeline = Timeline.model_validate(snap["timelines"][timeline_id])
                expects = (snap["manifest"].get("firmware") or {}).get("expects") or ""
                actions = {
                    key: Action.model_validate(item) for key, item in snap["manifest"].get("actions", {}).items()
                }
                declared = {key: item.get("values") for key, item in snap["manifest"].get("tags", {}).items()}
            except Exception:  # noqa: BLE001 - whatever went wrong, the armed recorder must not be left running
                with suppress(Exception):
                    self.recorder.stop()
                raise RunError("Could not read the run that was just started. Try again.") from None
            run = _Run(ref, timeline_id, timeline, expects, [])
            run.actions, run.declared, run.project_dir = actions, declared, str(snap.get("path") or "")
            run.presets = self._presets(timeline, snap["manifest"])
            run.steps = [self._instance(step, 1, "pending") for step in timeline.steps]
            run.attempts = {step.id: 1 for step in timeline.steps}
            self._run = run
            self._persist(
                run,
                timeline={
                    "id": timeline_id,
                    "name": timeline.name,
                    "frequency": timeline.frequency,
                    "recording": timeline.recording.model_dump(mode="json", by_alias=True),
                },
            )
            if timeline.recording.from_ == "start":
                self._open_window(run)
            self._enter(run, 0)
            self._settle(run)
            return ref

    @staticmethod
    def _presets(timeline: Timeline, manifest: dict) -> dict[str, ScreenPreset]:
        """The screen presets the timeline's `screen-log` fields name, as the run's snapshot has them."""
        found: dict[str, ScreenPreset] = {}
        for step in timeline.steps:
            for item in screen_fields(step):
                if item.screen in found:
                    continue
                try:
                    own = (manifest.get("screens") or {}).get(item.screen)
                    found[item.screen] = (
                        ScreenPreset.model_validate(own) if own is not None else resolve_preset(item.screen)
                    )
                except (PresetError, ValueError):
                    continue  # the project check already refuses a missing preset; this field just has no screens
        return found

    @staticmethod
    def _instance(step, attempt: int, status: str) -> dict:
        found = {
            "uid": f"{step.id}#{attempt}",
            "step_id": step.id,
            "attempt": attempt,
            "block": step.block,
            "status": status,
            "t_start": None,
            "t_end": None,
            "wall_start": None,
            "wall_end": None,
        }
        expect = getattr(step, "expect", None)
        if expect is not None:
            found["expect"] = expect.model_dump()
        return found

    # -- moving through the steps --

    def _enter(self, run: _Run, index: int) -> None:
        """Make step `index` active, and keep going while steps finish themselves."""
        while True:
            run.index = index
            step = run.timeline.steps[index]
            inst = next(item for item in run.steps if item["step_id"] == step.id and item["status"] == "pending")
            self._activate(run, step, inst)
            if run.cur is not inst or inst["status"] != "active":
                return  # the run ended or moved on while activating
            if not REGISTRY[step.block].activate(self, step, inst):
                return
            self._close(run, inst, "done")
            index += 1
            if index >= len(run.timeline.steps):
                self._complete(run)
                return

    def _activate(self, run: _Run, step, inst: dict) -> None:
        recording = run.timeline.recording
        if run.window == "before" and step.id == recording.from_:
            self._open_window(run)
        inst.update(status="active", wall_start=self.now(), t_start=self._t(run))
        run.cur = inst
        self._open_drafts(run, step, inst)
        self._publish_bind(run)
        if step.id == recording.to and run.window == "recording" and run.stop_at is None:
            run.stop_at = self.now() + float(recording.stop_after_s)
            if recording.stop_after_s == 0:
                self._stop_recording(run)

    def _open_window(self, run: _Run) -> None:
        run.window = "recording"
        self.recorder.begin_window()

    def _close(self, run: _Run, inst: dict, status: str, *, reason: str | None = None) -> None:
        inst.update(status=status, wall_end=self.now(), t_end=self._t(run))
        if reason:
            inst["reason"] = reason
        self._publish_bind(run)

    def _advance(self, run: _Run) -> None:
        if run.index + 1 >= len(run.timeline.steps):
            self._complete(run)
        else:
            self._enter(run, run.index + 1)

    def _complete(self, run: _Run) -> None:
        """Every step is done. Recording may still run for `stop_after_s` after the last one."""
        run.cur = None
        run.phase = "finishing"
        if run.window == "before":
            self._end(run, "completed")
            return
        if run.window == "recording" and run.stop_at is None:
            run.stop_at = self.now() + float(run.timeline.recording.stop_after_s)
        self._settle(run)

    def _settle(self, run: _Run) -> None:
        """Stop recording when its time has come, close a finished run, then save and publish."""
        if run.window == "recording" and run.stop_at is not None and self.now() >= run.stop_at:
            self._stop_recording(run)
        if run.phase == "finishing" and run.window == "after":
            self._end(run, "completed")
        else:
            self._save(run)

    def _stop_recording(self, run: _Run) -> None:
        run.t_end = self.recorder.capture_time()
        run.window = "after"
        run.stop_at = None
        with suppress(Exception):  # nothing recording is fine: the aim is that it is stopped
            self.recorder.stop()
        if run.t_end is None:
            run.t_end = self._recorded_seconds(run)

    def _recorded_seconds(self, run: _Run) -> float | None:
        try:
            seconds = self.store.read(run.ref).get("seconds")
        except (OSError, ValueError):
            return None
        return float(seconds) if isinstance(seconds, int | float) and seconds else None

    def _end(self, run: _Run, kind: str, *, reason: str | None = None, interrupt: bool = False) -> None:
        self._stop_actions(run)
        run.phase = "ended"
        run.cur = None
        run.ended = {"kind": kind, **({"reason": reason} if reason else {})}
        self._close_drafts(run, None, "abandoned", reason or kind)
        if run.window in ("before", "recording"):
            # Armed and waiting, or recording: either way the recorder must not outlive the run.
            run.t_end = self.recorder.capture_time() if run.window == "recording" else None
            run.window = "after"
            with suppress(Exception):
                self.recorder.stop()
            if run.t_end is None:
                run.t_end = self._recorded_seconds(run)
        self._publish_bind(run)
        self._save(run, interrupt=reason if interrupt else None, aborted=reason if kind == "aborted" else None)

    # -- commands --

    def command(self, uid: str, verb: str, body: dict | None = None):
        body = body if isinstance(body, dict) else {}
        with self._lock:
            self._drain()
            run = self._run
            if run is None or run.phase != "running" or run.cur is None or run.cur["uid"] != uid:
                raise RunError(_NO_STEP, stale=True)
            inst = run.cur
            step = run.step(inst["step_id"])
            self._device = str(body.get("device") or "")[:40] if verb in ("input", "override") else ""
            if verb in ("skip", "redo") and (inst.get("action") or {}).get("status") == "running":
                raise RunError("Stop the action first, then you can skip or redo this step")
            if verb in ("skip", "redo"):
                self._guard_screens(run, uid, verb, body)
            try:
                if verb == "skip":
                    self._close(run, inst, "skipped")
                    self._advance(run)
                elif verb == "redo":
                    self._redo(run, step, inst)
                elif REGISTRY[step.block].command(self, step, inst, verb, body):
                    self._close(run, inst, inst.pop("close_as", "done"))
                    self._advance(run)
            except StepError as error:
                raise RunError(str(error), error.status, error.fields) from None
            self._settle(run)
            return self._view(run)

    def _guard_screens(self, run: _Run, uid: str, verb: str, body: dict) -> None:
        """Skip or Redo on a step with screens asks first; with `discard` the draft is left behind, photos kept."""
        count = self._shots_of(run, uid)
        if not count:
            return
        if body.get("discard") is not True:
            what = f"{count} screen" + ("" if count == 1 else "s")
            raise RunError(
                f"The phone has {what} for this step. {verb.capitalize()} anyway? The photos stay in the run folder.",
                409,
                {"discard": "confirm"},
            )
        self._close_drafts(run, uid, "abandoned", "skipped" if verb == "skip" else "redone")

    def _redo(self, run: _Run, step, inst: dict) -> None:
        t_to = self._t(run)
        if inst["t_start"] is not None and t_to is not None and t_to > inst["t_start"]:
            run.superseded.append({"attempt_uid": inst["uid"], "t_from": inst["t_start"], "t_to": t_to})
        # A failed or timed-out attempt stays what it was; any other attempt is marked redone.
        self._close(run, inst, inst["status"] if inst["status"] in ("failed", "timeout") else "overridden")
        attempt = run.attempts[step.id] + 1
        run.attempts[step.id] = attempt
        fresh = self._instance(step, attempt, "pending")
        run.steps.insert(run.steps.index(inst) + 1, fresh)
        self._publish_bind(run)
        self._activate(run, step, fresh)
        if REGISTRY[step.block].activate(self, step, fresh):
            self._close(run, fresh, "done")
            self._advance(run)

    def abort(self, reason: str):
        reason = " ".join(str(reason or "").split())
        if not reason:
            raise RunError("Say why you are stopping", 400, {"reason": "A reason is needed"})
        if len(reason) > _REASON_LIMIT:
            raise RunError(f"Keep the reason to {_REASON_LIMIT} characters", 400, {"reason": "Too long"})
        with self._lock:
            self._drain()
            run = self._run
            if run is None or run.phase != "running":
                raise RunError("There is no run to abort")
            if run.cur is not None:
                self._close(run, run.cur, "aborted", reason=reason)
            self._end(run, "aborted", reason=reason)
            return self._view(run)

    def stop_run(self) -> bool:
        """The Stop button for a timeline run: an abort in the owner's words. False when no timeline run is going."""
        with self._lock:
            run = self._run
            if run is None or run.phase == "ended":
                return False
            if run.phase == "running":
                self.abort("Stopped by the owner")
            else:
                self._stop_recording(run)
                self._settle(run)
            return True

    def restore(self, project: str, run_id: str, t0: float) -> dict:
        """Put a superseded key-up back (it started at `t0`). Works on any finished run too."""
        with self._lock:
            ref = self.store.ref(project, run_id)
            if ref is None:
                raise RunError("That run does not exist", 404)
            run = self._run if self._run is not None and self._run.ref == ref else None
            if run is not None:
                if not keys.in_span(run.superseded, t0):
                    raise RunError("That key-up was not set aside by a redo", 400)
                if not keys.is_restored(run.restored, t0):
                    run.restored.append(t0)
                self._save(run)
            else:
                outcome: list[bool] = []

                def change(record: dict) -> None:
                    outcome.append(keys.restore(record, t0))

                self.store.modify(ref, change)
                if not outcome or not outcome[0]:
                    raise RunError("That key-up was not set aside by a redo", 400)
            self._reanalyse(ref)
            return {"restored": t0}

    def _reanalyse(self, ref: RunRef) -> None:
        """The results are immutable per revision, so a restored key-up shows from the next one. Only the tests and the
        table change, so a run that has a revision is tested again; one that has none is analysed."""
        if self.analysis is None or self.recorder.is_recording(ref):
            return
        retest = getattr(self.analysis, "retest", None)
        if retest is not None and self._has_revision(ref):
            with suppress(Exception):
                retest(ref)
            return
        with suppress(Exception):
            if self.store.path(ref, "iq.u8").stat().st_size:
                self.analysis.request(ref)

    # -- actions and checks --

    def _stop_actions(self, run: _Run) -> None:
        """The run is over: a command still running for it is killed, and its record says so."""
        running = [item for item in run.steps if (item.get("action") or {}).get("status") == "running"]
        if not running:
            return
        if self.lane is not None:
            self.lane.cancel("aborted")
        for inst in running:
            inst["action"].update(status="aborted", ended=self.now(), message="The run ended")
            inst["action"].pop("stopping", None)

    def device(self) -> str:
        return self._device

    def prepare_action(self, step, inst: dict) -> None:
        """Work out what the step will run, so the card shows it before it does. Sets `inst["action"]`."""
        run = self._run
        action = run.actions.get(step.action)
        rec: dict = {
            "id": step.action,
            "kind": step.block,
            "status": "waiting",
            "confirm": getattr(step, "confirm", None),
        }
        inst["action"] = rec
        if action is None:
            return self._cannot(run, inst, f"This project has no action called {step.action!r}")
        ctx = ResolveContext(
            run_dir=run.ref.dir,
            run_id=run.ref.id,
            project_dir=Path(run.project_dir),
            step=step.id,
            firmware=run.firmware,
            tags=run.tags.current,
            declared=run.declared,
            env=self.env,
        )
        try:
            resolved = resolve(action, ctx)
        except TemplateError as error:
            return self._cannot(run, inst, str(error))
        rec.update(
            argv=resolved.argv,
            parts=[[[text, lit] for text, lit in item] for item in resolved.parts],
            cwd=str(resolved.cwd),
            env=[{"name": name, "set": name not in resolved.missing_env} for name in resolved.env_names],
            timeout_s=default_timeout(action),
            started=None,
            ended=None,
            exit=None,
            log=None,
            shell=resolved.shell,
            firmware=any(
                match.group(1) == "firmware"
                for item in [*action.argv, action.cwd or ""]
                for match in PLACEHOLDER.finditer(item)
            ),
            track_s=self._last_duration(run, step.id) if step.block == "action" else None,
        )
        if action.results is not None:
            # Where the command will write its results: the project's templated path, filled like any argument. The
            # analysis resolves it inside this run's folder only (workbench.analysis.external).
            target: dict = {"name": action.results.name, "path": None}
            try:
                target["path"] = "".join(text for text, _ in fill_argument(action.results.path, ctx))
            except TemplateError as error:
                target["error"] = f"The results path could not be filled in: {error}"
            rec["results"] = target
        if resolved.missing_env:
            rec.update(status="blocked", message=f"needs {', '.join(resolved.missing_env)} in the server's environment")

    def _cannot(self, run: _Run, inst: dict, message: str) -> None:
        inst["action"].update(status="error", message=message)
        self._close(run, inst, "failed", reason=message)

    def _last_duration(self, run: _Run, step_id: str) -> float | None:
        """How long this step ran the last time this timeline did it (the action clock's scale), if it ever did.
        Read from the project's 20 newest run folders once per (project, timeline), then kept up to date as actions finish."""
        key = (run.ref.project, run.timeline_id)
        if key not in self._durations:
            self._durations[key] = self._scan_durations(run)
        return self._durations[key].get(step_id)

    def _scan_durations(self, run: _Run) -> dict[str, float]:
        found: dict[str, float] = {}
        with suppress(Exception):
            folders = sorted(
                (item for item in self.store.project_dir(run.ref.project).iterdir() if item.is_dir()), reverse=True
            )
            for folder in [item for item in folders if item.name != run.ref.id][:_SCAN_RUNS]:  # ids sort by time
                try:
                    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if (record.get("timeline") or {}).get("id") != run.timeline_id:
                    continue
                for inst in reversed(record.get("steps") or []):
                    rec = inst.get("action") or {}
                    started, ended = rec.get("started"), rec.get("ended")
                    if (
                        rec.get("status") == "ok"
                        and isinstance(started, int | float)
                        and isinstance(ended, int | float)
                        and ended > started
                    ):
                        found.setdefault(inst.get("step_id"), round(ended - started, 1))
        return found

    def run_action(self, step, inst: dict) -> None:
        """Start the prepared command. Raises `StepError` when it cannot be started now."""
        run = self._run
        rec = inst["action"]
        if rec["status"] != "waiting":
            raise StepError("This step is not waiting to start")
        if self.lane is None:
            raise StepError("Commands cannot run here")
        names = [item["name"] for item in rec["env"]]
        ref, uid = run.ref, inst["uid"]
        job = Job(
            uid=uid,
            run=f"{ref.project}/{ref.id}",
            argv=list(rec["argv"]),
            cwd=Path(rec["cwd"]),
            env=child_env(names, self.env),
            secrets=secrets_of(names, self.env),
            timeout_s=rec["timeout_s"],
            log=self.store.path(ref, f"actions/{uid}.log"),
            on_exit=lambda outcome: self._events.append(("action", ref, uid, outcome)),
            on_start=lambda pgid: self._events.append(("pgid", ref, uid, pgid)),
        )
        try:
            self.lane.start(job)
        except LaneBusy as error:
            raise StepError(str(error)) from None
        rec.update(status="running", started=self.now(), log=f"actions/{uid}.log", message=None)

    def start_when_ready(self, step, inst: dict) -> None:
        """A step that needs no confirmation starts at once; if the lane is busy it waits for a press of Go."""
        if inst["action"]["status"] != "waiting" or getattr(step, "confirm", None):
            return
        try:
            self.run_action(step, inst)
        except StepError as error:
            inst["action"]["message"] = str(error)

    def stop_action(self, inst: dict) -> None:
        rec = inst.get("action") or {}
        if rec.get("status") != "running":
            raise StepError("Nothing is running for this step")
        if self.lane is not None:
            self.lane.cancel("stopped")
        rec["stopping"] = True

    def record_override(self, inst: dict, note: str) -> None:
        inst["override"] = {"at": _iso(self.now()), "device": self._device, "note": note}
        inst["close_as"] = "overridden"

    def _action_exited(self, run: _Run, uid: str, outcome) -> None:
        inst = next((item for item in run.steps if item["uid"] == uid), None)
        rec = (inst or {}).get("action")
        if rec is None or rec.get("status") != "running":
            return
        self._settle_action(run, inst, rec, uid, outcome)
        if rec.get("results"):
            # An action that writes results: the next analysis revision picks its file up (or says why it cannot).
            # The record is saved by now, so the analysis worker reads the step as it ended.
            with suppress(Exception):
                self._persist(run)
                self._reanalyse(run.ref)

    def _settle_action(self, run: _Run, inst: dict, rec: dict, uid: str, outcome) -> None:
        rec.pop("stopping", None)
        rec.update(ended=outcome.ended, exit=outcome.exit, status=outcome.status)
        rec.pop("pgid", None)
        if outcome.status == "ok" and isinstance(rec.get("started"), int | float) and rec["kind"] == "action":
            self._durations.setdefault((run.ref.project, run.timeline_id), {})[inst["step_id"]] = round(
                max(0.1, self.now() - rec["started"]), 1
            )
        if run.cur is not inst:
            self._save(run)
            return
        if outcome.status == "ok":
            self._close(run, inst, "done")
            self._advance(run)
        else:
            code = outcome.exit
            reason = {
                "timeout": f"Timed out after {rec['timeout_s']:g} s",
                "stopped": "stopped by you",
                "error": outcome.error or "The command could not start",
            }.get(
                outcome.status,
                f"Ended by signal {-code}" if isinstance(code, int) and code < 0 else f"Exited with code {code}",
            )
            rec["message"] = reason
            self._close(run, inst, "timeout" if outcome.status == "timeout" else "failed", reason=reason)
        self._settle(run)

    # -- what handlers ask for (the `Context`) --

    def apply_tags(self, tags: dict, uid: str) -> None:
        run = self._run
        run.tags.apply(tags, self._t(run), self.now(), uid)
        self._publish_bind(run)

    def record_input(self, uid: str, step, values: dict, keyup_t: float | None) -> None:
        run = self._run
        entry = {
            "step_uid": uid,
            "bind": "run" if step.bind == "run" else "keyup",
            "t": keyup_t,
            "values": values,
            "at": _iso(self.now()),
            "device": self._device,
        }
        screens = self._submit_drafts(run, uid)
        if screens:
            entry["screens"] = screens
        run.inputs.append(entry)
        self._persist(run)
        retest = getattr(self.analysis, "retest", None)  # the tests phase adds this; until then nothing re-tests
        if retest is not None and self._has_revision(run.ref):
            with suppress(Exception):
                retest(run.ref)

    def _has_revision(self, ref: RunRef) -> bool:
        with suppress(OSError, ValueError):
            return bool(self.store.read(ref).get("analysis", {}).get("current_rev"))
        return False

    def latest_keyup_t(self) -> float | None:
        run = self._run
        found = self.recorder.live_keyups(f"{run.ref.project}/{run.ref.id}")
        return (found[-1]["t0"] + found[-1]["t1"]) / 2 if found else None

    def heard(self, uid: str) -> int:
        """How many live key-ups started during step attempt `uid`: the count the page shows as "1 of 2"."""
        run = self._run
        return sum(1 for row in self.recorder.live_keyups(f"{run.ref.project}/{run.ref.id}") if row.get("step") == uid)

    def keyed(self) -> bool:
        """The radio is on air, or a key-up has ended but is not published yet."""
        run = self._run
        return self.recorder.live_on_air(f"{run.ref.project}/{run.ref.id}")

    def run_analysis(self, step) -> None:
        run = self._run
        if self.analysis is None:
            return
        with suppress(Exception):  # a failed analysis request must not stop the timeline
            if not self.store.path(run.ref, "iq.u8").stat().st_size:
                return
            if self.recorder.is_recording(run.ref):
                self.analysis.request(run.ref, now=True)
            elif not self.analysis.is_busy(run.ref):
                self.analysis.request(run.ref)

    # -- events from the recorder, and time --

    def tick(self) -> None:
        with self._lock:
            self._drain()
            run = self._run
            if run is not None and run.phase != "ended":
                self._settle_timed(run)
                self._tick_step(run)

    def _tick_step(self, run: _Run) -> None:
        """Let the active step move itself on: a timer at zero, a prompt after its key-ups (`auto_advance`)."""
        inst = run.cur
        if run.phase != "running" or inst is None or inst["status"] != "active":
            return
        step = run.step(inst["step_id"])
        try:
            outcome = REGISTRY[step.block].tick(self, step, inst)
        except StepError:
            return
        if outcome == ADVANCE:
            self._close(run, inst, "done")
            self._advance(run)
            self._settle(run)
        elif outcome == CHANGED:
            self._save(run)

    def _settle_timed(self, run: _Run) -> None:
        if run.window == "recording" and run.stop_at is not None and self.now() >= run.stop_at:
            self._stop_recording(run)
            if run.phase == "finishing":
                self._end(run, "completed")
            else:
                self._save(run)

    def _drain(self) -> None:
        while self._events:
            event = self._events.popleft()
            run = self._run
            if run is None or run.phase == "ended" or event[1] != run.ref:
                continue
            if event[0] == "pgid":
                inst = next((item for item in run.steps if item["uid"] == event[2]), None)
                if inst is not None and (inst.get("action") or {}).get("status") == "running":
                    inst["action"]["pgid"] = event[3]  # so a restart can find a command the server left behind
                    self._save(run)
            elif event[0] == "action":
                self._action_exited(run, event[2], event[3])
            elif event[0] == "mark":
                _, _, mark, tags = event
                run.tags.apply(tags, mark["t"], self.now(), f"marker:{mark['key']}")
                self._publish_bind(run)
                self._save(run)
            elif run.window in ("before", "recording"):
                # The recorder ended on its own: the dongle failed, or the length ceiling was reached.
                error = event[2]
                run.window = "after"
                run.t_end = self._recorded_seconds(run)
                reason = error or "The recording reached its longest allowed length"
                if run.phase == "running":
                    if run.cur is not None:
                        self._close(run, run.cur, "aborted", reason=reason)
                    self._end(run, "aborted", reason=reason)
                else:
                    self._end(run, "completed")
            elif run.window == "after" and run.phase == "finishing":
                self._end(run, "completed")

    # -- publishing and saving --

    def _publish_bind(self, run: _Run) -> None:
        starts = tuple((item["t_start"], item["uid"]) for item in run.steps if item["t_start"] is not None)
        self._bind = (run.ref, tuple(deepcopy(run.tags.timeline)), starts)

    def _persist(self, run: _Run, **extra) -> None:
        def change(record: dict) -> None:
            record.update(
                steps=deepcopy(run.steps),
                tags_timeline=deepcopy(run.tags.timeline),
                inputs=deepcopy(run.inputs),
                superseded=deepcopy(run.superseded),
                restored=list(run.restored),
                screen_drafts=deepcopy(run.screen_drafts),
                screen_orphans=deepcopy(run.screen_orphans),
                **extra,
            )

        self.store.modify(run.ref, change)

    def _save(self, run: _Run, *, interrupt: str | None = None, aborted: str | None = None) -> None:
        extra: dict = {}
        if aborted is not None:
            # Only the engine's own key: the tests phase owns `verdict.computed` and `verdict.override`.
            def change(record: dict) -> None:
                verdict = record.get("verdict") if isinstance(record.get("verdict"), dict) else {}
                record.update(
                    verdict={**verdict, "aborted": aborted},
                    steps=deepcopy(run.steps),
                    tags_timeline=deepcopy(run.tags.timeline),
                    inputs=deepcopy(run.inputs),
                    superseded=deepcopy(run.superseded),
                    restored=list(run.restored),
                    screen_drafts=deepcopy(run.screen_drafts),
                    screen_orphans=deepcopy(run.screen_orphans),
                )

            self.store.modify(run.ref, change)
        else:
            self._persist(run, **extra)
        if interrupt is not None:
            self.store.modify(run.ref, lambda record: keys.interrupt_steps(record, interrupt, self.now()))
        self._publish_state(run)

    def _publish_state(self, run: _Run | None) -> None:
        self.hub.publish_state("run", None if run is None else self._view(run))
        self._publish_screens(run)

    def _publish(self) -> None:
        self._publish_state(self._run)

    def _drop_ended(self) -> None:
        """A new run replaces the last, ended one in the published state."""
        if self._run is not None and self._run.phase == "ended":
            self._run = None
            self._bind = (None, (), ())

    def discard_ended(self) -> None:
        """A free run is starting: the last timeline run's card goes away."""
        with self._lock:
            if self._run is not None and self._run.phase == "ended":
                self._drop_ended()
                self._publish()

    def _values(self, run: _Run) -> dict:
        return {**run.tags.current, "run_id": run.ref.id, "firmware": run.firmware}

    def _view(self, run: _Run) -> dict:
        values = self._values(run)
        steps = run.timeline.steps
        current = None
        if run.cur is not None:
            step = run.step(run.cur["step_id"])
            current = {
                "uid": run.cur["uid"],
                "step_id": step.id,
                "block": step.block,
                "text": fill(step.text, values),
                "hint": fill(step.hint, values),
                "group": step.group,
                "attempt": run.cur["attempt"],
                "status": run.cur["status"],
                "timer_end": run.cur.get("timer_end"),
                "auto_advance": False,
                "advance_at": None,
                "advance_left": None,
                "advance_held": None,
                "advance_paused": False,
                "fields": None,
                "choose": None,
                "expect": None,
                "cue_s": getattr(step, "cue_s", None),
                "screens": bool(screen_fields(step)),
                **REGISTRY[step.block].view(step, run.cur),
            }
        ahead = steps[run.index + 1 : run.index + 1 + _UP_NEXT] if run.cur is not None else []
        return {
            "run": {"project": run.ref.project, "id": run.ref.id},
            "timeline": {"id": run.timeline_id, "name": run.timeline.name},
            "state": run.phase,
            "ended": run.ended,
            "total": len(steps),
            "index": run.index,
            "current": current,
            "up_next": [
                {"step_id": item.id, "block": item.block, "text": fill(item.text, values), "group": item.group}
                for item in ahead
            ],
            "tags": run.tags.current,
            "recording": {"window_state": run.window, "stop_at": run.stop_at},
            "now": self.now(),  # the server's wall clock, so a browser can count timers against it
        }

    def output(self, uid: str) -> dict:
        """The last lines a step's command printed: from the lane while it has them, else from the run's log file."""
        with self._lock:
            run = self._run
            inst = next((item for item in run.steps if item["uid"] == uid), None) if run is not None else None
            rec = (inst or {}).get("action") or {}
            if not rec.get("log"):
                raise RunError("That step has no output", 404)
            ref, status, code = run.ref, rec["status"], rec.get("exit")
        found = self.lane.tail(uid, f"{ref.project}/{ref.id}") if self.lane is not None else None
        if found is not None:
            return {"lines": found["lines"], "from_line": found["from_line"], "exit": found["exit"], "status": status}
        lines, total = [], 0
        try:
            with open(self.store.path(ref, rec["log"]), "rb") as file:  # count every line, keep only the last 200
                keep: deque[bytes] = deque(maxlen=200)
                for raw in file:
                    total += 1
                    keep.append(raw)
            lines = [raw.decode("utf-8", errors="replace").rstrip("\r\n") for raw in keep]
        except OSError:
            pass
        return {"lines": lines, "from_line": total - len(lines), "exit": code, "status": status}

    def view(self) -> dict | None:
        with self._lock:
            return None if self._run is None else self._view(self._run)

    def snapshot(self, ref: RunRef | None = None) -> dict | None:
        """The steps, tags, inputs and superseded spans of the engine's run, or of any run folder's `run.json`."""
        with self._lock:
            run = self._run
            if run is not None and (ref is None or run.ref == ref):
                return {
                    "run": {"project": run.ref.project, "id": run.ref.id},
                    "state": run.phase,
                    "ended": run.ended,
                    "steps": deepcopy(run.steps),
                    "tags_timeline": deepcopy(run.tags.timeline),
                    "inputs": deepcopy(run.inputs),
                    "superseded": deepcopy(run.superseded),
                    "restored": list(run.restored),
                }
        if ref is None:
            return None
        try:
            record = self.store.read(ref)
        except (OSError, ValueError):
            return None
        if "steps" not in record:
            return None
        return {
            "run": {"project": ref.project, "id": ref.id},
            "state": "ended",
            "ended": None,
            **{key: record.get(key, []) for key in ("steps", "tags_timeline", "inputs", "superseded", "restored")},
        }
