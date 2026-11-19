import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import RLock, Thread
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from workbench import version
from workbench.config import Config, coerce_frequency
from workbench.server.ws import Hub
from workbench.store.disk import OVERHEAD_BYTES, DiskCapError, ensure_room, usage_by_project
from workbench.store.runs import RunRef, RunStore

_GAIN_ZERO = "gain 0 is automatic gain, not 0 dB; the profiling captures clipped 21–27 % of samples this way"
_FALLBACK = "librtlsdr could not be loaded. Using rtl_sdr."
_NO_DIGITAL_AGC = "rtl_sdr does not support digital AGC."
_BUSY = "One run at a time: stop the current run first"
_NO_RUN = "Nothing is recording"
_PROJECT_PATH = Path(__file__).resolve().parents[1] / "builtin/projects/default/project.json"


class RunRequest(BaseModel):
    frequency: float | None = None
    gain: Literal["auto"] | Annotated[float, Field(strict=True, ge=0, le=50)] | None = None
    digital_agc: Annotated[bool, Field(strict=True)] | None = None
    ppm: Annotated[int, Field(strict=True, ge=-200, le=200)] | None = None
    sample_rate: Annotated[int, Field(strict=True)] | None = None
    max_s: Annotated[int, Field(strict=True, ge=1, le=3600)] = 3600
    label: Annotated[str, Field(max_length=80)] = ""

    @field_validator("frequency", mode="before")
    @classmethod
    def frequency_in_hz(cls, value):
        if value is None:
            return None
        try:
            return coerce_frequency(value)
        except (ValueError, OverflowError):
            raise ValueError("Enter a frequency between 24 MHz and 1.7 GHz") from None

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


class RecordingError(ValueError):
    pass


@dataclass
class _Active:
    ref: RunRef
    process: subprocess.Popen
    source: str
    gain: float | str
    rate: int
    warnings: list[str]
    max_samples: int
    stop_at: float | None = None
    watcher: Thread | None = None


class RecordingController:
    def __init__(self, cfg: Config, hub: Hub, *, demo: bool, demo_iq: Path | None):
        self.cfg = cfg
        self.hub = hub
        self.store = RunStore(cfg.data_dir, cfg.disk_cap_bytes)
        self.source = "demo" if demo else cfg.recorder
        self.demo_iq = demo_iq
        self.project = json.loads(_PROJECT_PATH.read_text(encoding="utf-8"))
        self._lock = RLock()
        self._active: _Active | None = None
        self._last: RunRef | None = None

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
                return
            watcher = self._request_stop(self._active)
        watcher.join()

    def defaults(self) -> dict:
        dongle = self.cfg.dongle
        return {
            "frequency_hz": self.cfg.default_frequency_hz,
            "gain": "auto" if dongle.gain_db == 0 else dongle.gain_db,
            "digital_agc": dongle.digital_agc,
            "ppm": dongle.ppm,
            "sample_rate": dongle.sample_rate,
            "offset_hz": dongle.offset_hz,
        }

    def _disk(self) -> dict:
        return {
            "used": sum(usage_by_project(self.store.root).values()),
            "cap": self.cfg.disk_cap_bytes,
            "free": shutil.disk_usage(self.store.root.parent).free,
        }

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

    def start(self, req: RunRequest) -> RunRef:
        with self._lock:
            if self._active is not None:
                raise RecordingError(_BUSY)
            defaults = self.defaults()
            settings = RunRequest.model_validate(
                {
                    "frequency": self.cfg.default_frequency_hz,
                    "gain": self.cfg.dongle.gain_db,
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

            disk = self._disk()
            try:
                ensure_room(OVERHEAD_BYTES + 2, cap=disk["cap"], used=disk["used"], free_bytes=disk["free"])
            except DiskCapError as exc:
                self._publish("error", error=str(exc))
                raise
            room = min(disk["cap"] - disk["used"], disk["free"]) - OVERHEAD_BYTES
            max_samples = min(settings.max_s * rate, room // 2)
            recorder_warnings = [*warnings, _NO_DIGITAL_AGC] if self.source == "rtl_sdr" else warnings
            ref = self.store.create(
                self.project["id"],
                "free",
                {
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
            ]
            if self.source == "demo":
                argv.extend(["--offset", str(offset)])
                if self.demo_iq is not None:
                    argv.extend(["--demo-iq", str(self.demo_iq)])
            argv.append(str(self.store.path(ref, "iq.u8")))
            try:
                with self.store.path(ref, "rtl.log").open("xb") as log:
                    process = subprocess.Popen(
                        argv,
                        start_new_session=True,
                        stdin=subprocess.DEVNULL,
                        stderr=log,
                    )
            except OSError:
                self.store.discard(ref)
                error = "Could not start the recorder"
                self._publish("error", error=error)
                raise RecordingError(error) from None

            active = _Active(ref, process, self.source, gain, rate, warnings, max_samples)
            self._active = active
            active.watcher = Thread(target=self._watch, args=(active,), name="recorder-watcher", daemon=True)
            active.watcher.start()
            self._publish("starting", active=active)
            return ref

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
                raise RecordingError(_NO_RUN)
            watcher = self._request_stop(self._active)
        watcher.join()

    def _watch(self, active: _Active) -> None:
        try:
            while True:
                try:
                    rc = active.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    with self._lock:
                        rec = self._read_rec(active.ref)
                        if active.stop_at is not None:
                            if time.monotonic() - active.stop_at >= 5:
                                self._signal(active, signal.SIGKILL)
                            state = "stopping"
                        else:
                            state = "recording" if rec and rec["first_buffer_unix"] is not None else "starting"
                        self._publish(state, active=active, rec=rec)
                else:
                    with self._lock:
                        if rc != 0:
                            self._signal(active, signal.SIGKILL)
                        try:
                            self.on_exit(active, rc)
                        finally:
                            self._active = None
                    return
        except (OSError, ValueError):
            with self._lock:
                if self._active is active:
                    self._signal(active, signal.SIGKILL)
                    active.process.wait()
                    self._active = None
                self._last = active.ref
                self._publish("error", error="Could not save the recording status")

    def on_exit(self, active: _Active, returncode: int) -> None:
        ref = active.ref
        rec = self._read_rec(ref) or {}
        iq = self.store.path(ref, "iq.u8")
        nbytes = iq.stat().st_size if iq.is_file() else 0
        error = rec.get("error")
        if not error and returncode != 0:
            if returncode == -signal.SIGTERM and active.stop_at is not None and nbytes == 0:
                error = None
            elif returncode == -signal.SIGKILL and active.stop_at is not None:
                error = "The recorder could not stop cleanly"
            else:
                error = "The recorder stopped unexpectedly"
        if nbytes == 0:
            self.store.discard(ref)
            if error:
                self._publish("error", active=active, rec=rec, error=error, discarded=True)
            else:
                self._publish("idle")
            return

        source, warnings = self._recorder_details(active, rec)
        self.store.update(
            ref,
            recorder={"source": source, "warnings": warnings},
            seconds=nbytes // 2 / active.rate,
            samples=nbytes // 2,
            expected_samples=rec.get("expected_samples", 0),
            gaps=rec.get("gaps", []),
            clip_frac=rec.get("clip_samples", 0) / nbytes,
        )
        self.store.finish(ref, error, nbytes)
        self._last = ref
        self._publish(
            "error" if error else "idle", active=active if error else None, rec=rec if error else None, error=error
        )

    def current(self) -> dict | None:
        with self._lock:
            ref = self._active.ref if self._active else self._last
            if ref is None:
                return None
            return {**self.store.read(ref), "rec": self._read_rec(ref)}

    def add_mark(self, req: MarkerRequest) -> dict:
        with self._lock:
            active = self._active
            ref = active.ref if active else self._last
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
            labels = {marker["key"]: marker["label"] for marker in self.project["markers"]}
            label = req.text or labels.get(req.key) or (f"Marker {req.key}" if req.key else "Marker")
            return self.store.add_mark(
                active.ref, {"t": max(0, time.time() - first), "key": req.key, "label": label, "nonce": req.nonce}
            )
