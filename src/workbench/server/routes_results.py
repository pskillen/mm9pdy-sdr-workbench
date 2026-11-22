import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field
from starlette.responses import FileResponse, JSONResponse

from workbench.analysis import revs
from workbench.store.export import DOWNLOADS
from workbench.store.paths import PathError, inside
from workbench.store.runs import RunRef

router = APIRouter()
_IMMUTABLE = {"Cache-Control": "private, max-age=31536000, immutable"}
_NO_STORE = {"Cache-Control": "no-store"}
Rev = Annotated[int, PathParam(ge=1)]


class AnalyseRequest(BaseModel):
    now: Annotated[bool, Field(strict=True)] = False
    threshold_db: Annotated[float, Field(ge=1, le=40)] = 10.0


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _resolve(request: Request, project: str, run: str | None) -> RunRef | JSONResponse:
    wb = request.app.state.wb
    if project == "current" and run is None:
        ref = wb.recording.current_ref()
        return ref if ref is not None else _error("There is no run yet", 404)
    try:
        ref = wb.recording.store.ref(project, run or "")
    except PathError:
        return _error("That run does not exist", 404)
    return ref if ref is not None else _error("That run does not exist", 404)


def _read(ref: RunRef, rev: int, name: str):
    try:
        path = inside(revs.rev_dir(ref.dir, rev), Path(name))
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, PathError):
        return None


def _analyse(request: Request, body: AnalyseRequest, project: str, run: str | None = None):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    wb = request.app.state.wb
    recording = wb.recording.is_recording(ref)
    if recording and not body.now:
        return _error("This run is still recording. Stop it first, or choose Analyse now.", 409)
    if body.now and not recording:
        body = body.model_copy(update={"now": False})
    try:
        if not wb.recording.store.path(ref, "iq.u8").stat().st_size:
            return _error("This run has no samples to analyse", 409)
        job = wb.analysis.request(ref, now=body.now, threshold_db=body.threshold_db)
    except (OSError, RuntimeError):
        return _error("Could not start the analysis", 409)
    return JSONResponse({"queued": True, "provisional": job.provisional}, status_code=202)


def _headers(project: str) -> dict:
    """A revision at its own URL never changes. The `current` alias names a different run over time."""
    return _NO_STORE if project == "current" else _IMMUTABLE


def _revision(request: Request, rev: int, name: str, project: str, run: str | None = None):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    body = _read(ref, rev, name)
    if body is None:
        return _error("That revision is not available", 404)
    return JSONResponse(body, headers=_headers(project))


def _with_series(ref: RunRef, rev: int, result: dict) -> dict:
    """A result whose series sit in their own file (`series_file`, see the worker) comes back whole."""
    name = result.get("series_file")
    if isinstance(name, str):
        whole = _read(ref, rev, name)
        if isinstance(whole, dict):
            return whole
    return result


@router.post("/api/runs/current/analyse", status_code=202)
def analyse_current(request: Request, body: AnalyseRequest):
    return _analyse(request, body, "current")


@router.post("/api/runs/{project}/{run}/analyse", status_code=202)
def analyse_run(request: Request, project: str, run: str, body: AnalyseRequest):
    return _analyse(request, body, project, run)


@router.get("/api/runs/current/revs/{rev}/summary")
@router.get("/api/runs/{project}/{run}/revs/{rev}/summary")
def summary(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    return _revision(request, rev, "summary.json", project, run)


@router.get("/api/runs/current/revs/{rev}/capture")
@router.get("/api/runs/{project}/{run}/revs/{rev}/capture")
def capture(request: Request, rev: Rev, project: str = "current", run: str | None = None):
    return _revision(request, rev, "detector.json", project, run)


@router.get("/api/runs/current/revs/{rev}/keyups/{n}")
@router.get("/api/runs/{project}/{run}/revs/{rev}/keyups/{n}")
def keyup(
    request: Request, rev: Rev, n: Annotated[int, PathParam(ge=1)], project: str = "current", run: str | None = None
):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    results = {}
    for path in sorted(revs.rev_dir(ref.dir, rev).glob("*.json")):
        body = _read(ref, rev, path.name)
        found = body.get("keyups") if isinstance(body, dict) else None
        if isinstance(found, dict) and isinstance(found.get(str(n)), dict):
            results[found[str(n)].get("name", path.stem)] = _with_series(ref, rev, found[str(n)])
    if not results:
        return _error("That revision is not available", 404)
    return JSONResponse({"n": n, "results": results}, headers=_headers(project))


@router.get("/api/runs/current/revs/{rev}/clips/{n}.wav")
@router.get("/api/runs/{project}/{run}/revs/{rev}/clips/{n}.wav")
def clip(
    request: Request, rev: Rev, n: Annotated[int, PathParam(ge=1)], project: str = "current", run: str | None = None
):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    try:
        path = inside(revs.rev_dir(ref.dir, rev), Path("clips") / f"k{n:02d}.wav")
    except PathError:
        return _error("That clip is not available", 404)
    if not path.is_file():
        return _error("That clip is not available", 404)
    return FileResponse(path, media_type="audio/wav", headers=_headers(project))


@router.get("/api/runs/current/export/{name}")
@router.get("/api/runs/{project}/{run}/export/{name}")
def download(request: Request, name: str, project: str = "current", run: str | None = None):
    """The export files, the capture and run.json as downloads. Only these names are served."""
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if name not in DOWNLOADS:
        return _error("That file is not available", 404)
    try:
        path = inside(ref.dir, Path(name) if name in ("iq.u8", "run.json") else Path("export") / name)
    except PathError:
        return _error("That file is not available", 404)
    if name == "iq.u8" and request.app.state.wb.recording.is_recording(ref):
        return _error("This run is still recording. Stop it before downloading the capture.", 409)
    if not path.is_file():
        return _error("That file is not available yet. Analyse the run first.", 404)
    types = {".json": "application/json", ".csv": "text/csv; charset=utf-8", ".u8": "application/octet-stream"}
    return FileResponse(path, media_type=types[path.suffix], filename=f"{ref.id}-{name}", headers=_NO_STORE)
