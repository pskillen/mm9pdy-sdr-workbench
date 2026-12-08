"""Shared helpers for the run-engine tests: a small project with any timeline, a fake recorder and a fake clock."""

import json
from pathlib import Path
from types import SimpleNamespace

from workbench.project import load_project, snapshot
from workbench.run.engine import RunEngine
from workbench.store.runs import RunStore

MANIFEST = {
    "schema": 1,
    "id": "rig",
    "name": "Rig",
    "workbench": ">=1.0,<2",
    "firmware": {"name": "fw", "expects": "9.9"},
    "frequencies": [{"id": "main", "label": "Main", "hz": 433400000, "bandwidth_hz": 12500}],
    "tags": {
        "radio": {"values": ["A", "B"]},
        "kind": {"values": ["voice", "data"]},
        "bandwidth": {"values": [12500, 25000]},
    },
    "markers": [
        {"key": "1", "label": "Voice", "tags": {"kind": "voice"}},
        {"key": "2", "label": "Data", "tags": {"kind": "data"}},
        {"key": "3", "label": "Plain"},
    ],
    "timelines": {"t": "timelines/t.json"},
}


def prompt(step_id, **extra):
    return {"id": step_id, "block": "prompt", "text": f"Do {step_id}", **extra}


def make_project(folder: Path, steps: list[dict], *, recording: dict | None = None, manifest: dict | None = None):
    """Write a project whose one timeline `t` has `steps`, load it and return it."""
    (folder / "timelines").mkdir(parents=True)
    (folder / "project.json").write_text(json.dumps({**MANIFEST, **(manifest or {})}), encoding="utf-8")
    body = {"name": "T", "frequency": "main", "steps": steps}
    if recording:
        body["recording"] = recording
    (folder / "timelines" / "t.json").write_text(json.dumps(body), encoding="utf-8")
    return load_project(folder)


class FakeHub:
    def __init__(self):
        self.parts: dict = {}

    def publish_state(self, part, value):
        self.parts[part] = value

    def publish(self, kind, payload):
        pass


class FakeClock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeRecorder:
    """Stands in for the recording controller: the capture clock is whatever the test says it is."""

    def __init__(self, store: RunStore, project):
        self.store = store
        self.project = project
        self.projects = SimpleNamespace(refresh_current=lambda: project)
        self.recording = False
        self.began = False
        self.t = 0.0
        self.stopped = 0
        self.keyups: list[dict] = []
        self.on_air = False
        self.engine: RunEngine | None = None
        self.ref = None

    def start(self, req, timeline_id):
        self.ref = self.store.create(
            self.project.id,
            "timeline",
            {
                "timeline_id": timeline_id,
                "project_snapshot": snapshot(self.project),
                "frequency_hz": 433400000,
                "dongle": {"sample_rate": 240000, "offset_hz": 50000},
            },
        )
        self.recording = True
        return self.ref

    def begin_window(self):
        self.began = True
        return True

    def capture_time(self):
        return self.t if self.recording and self.began else None

    def stop(self):
        if not self.recording:
            raise RuntimeError("Nothing is recording")
        self.recording = False
        self.stopped += 1
        self.store.finish(self.ref, None, 0)
        self.engine.recording_ended(self.ref, None)

    def is_recording(self, ref):
        return self.recording

    def live_keyups(self, run=None):
        return list(self.keyups)

    def live_on_air(self, run=None):
        return self.on_air


def make_engine(tmp_path, steps, **kw):
    """An engine over a fake recorder, hub and clock; returns (engine, recorder, clock, hub, store)."""
    project = make_project(tmp_path / "rig", steps, **{k: kw.pop(k) for k in ("recording", "manifest") if k in kw})
    store = RunStore(tmp_path / "data", 10**12)
    store.root.mkdir(parents=True)
    recorder = FakeRecorder(store, project)
    clock = FakeClock()
    hub = FakeHub()
    engine = RunEngine(recorder, hub, store, clock=clock, ticker=False, **kw)
    recorder.engine = engine
    return engine, recorder, clock, hub, store
