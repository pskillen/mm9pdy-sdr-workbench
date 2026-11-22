import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from workbench.analysis import revs
from workbench.store.paths import PathError, inside
from workbench.store.runs import RunRef

router = APIRouter()
_IMMUTABLE = {"Cache-Control": "private, max-age=31536000, immutable"}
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


def _revision(request: Request, rev: int, name: str, project: str, run: str | None = None, *, pick=None):
    ref = _resolve(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    body = _read(ref, rev, name)
    if body is not None and pick is not None:
        body = pick(body)
    if body is None:
        return _error("That revision is not available", 404)
    return JSONResponse(body, headers=_IMMUTABLE)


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
    def pick(levels: dict):
        found = levels.get("keyups", {}).get(str(n))
        return None if found is None else {"n": n, "results": {found["name"]: found}}

    return _revision(request, rev, "levels.json", project, run, pick=pick)
