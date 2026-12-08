"""The step commands of a timeline run. Every command names the step it is for; a step that is not the active one
gets a 409, which the page ignores. Starting a timeline run is `POST /api/runs {timeline}` (routes_runs)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from workbench.run.engine import RunError
from workbench.store.runs import SLUG

router = APIRouter()
Uid = Annotated[str, PathParam(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}#[0-9]{1,4}$")]
Verb = Literal["next", "skip", "redo", "start-timer", "hold", "input", "choose", "go", "override", "stop"]


class AbortRequest(BaseModel):
    reason: Annotated[str, Field(max_length=2000)] = ""


class RestoreRequest(BaseModel):
    t0: Annotated[float, Field(ge=0, allow_inf_nan=False)]


def refusal(error: RunError) -> JSONResponse:
    body = {"error": str(error)}
    if error.fields:
        body["fields"] = error.fields
    if error.stale:
        body["stale"] = True
    body.update(error.extra)
    return JSONResponse(body, status_code=error.status)


@router.get("/api/runs/current/steps")
def steps(request: Request):
    wb = request.app.state.wb
    found = wb.engine.snapshot(wb.recording.current_ref())
    return found if found is not None else {"run": None, "steps": []}


@router.get("/api/runs/current/steps/{uid}/output")
def output(request: Request, uid: Uid):
    """The last lines a check's or action's command printed, for a page that opened after they were sent."""
    try:
        return request.app.state.wb.engine.output(uid)
    except RunError as error:
        return refusal(error)


@router.post("/api/runs/current/steps/{uid}/{verb}")
def command(request: Request, uid: Uid, verb: Verb, body: dict | None = None):
    try:
        return request.app.state.wb.engine.command(uid, verb, body)
    except RunError as error:
        return refusal(error)


@router.post("/api/runs/current/abort")
def abort(request: Request, body: AbortRequest):
    try:
        return request.app.state.wb.engine.abort(body.reason)
    except RunError as error:
        return refusal(error)


@router.post("/api/runs/{project}/{run}/keyups/restore")
def restore(request: Request, project: str, run: str, body: RestoreRequest):
    if not SLUG.fullmatch(project) or not SLUG.fullmatch(run):
        return JSONResponse({"error": "That run does not exist"}, status_code=404)
    try:
        return request.app.state.wb.engine.restore(project, run, body.t0)
    except RunError as error:
        return refusal(error)
