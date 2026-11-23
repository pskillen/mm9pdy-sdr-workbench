"""The runs library: list and search, rename and annotate, delete one, clear all, and the disk gauge."""

import shutil
from typing import Annotated, Any

from fastapi import APIRouter, Body, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse, Response

from workbench.store.disk import usage_by_project
from workbench.store.paths import PathError
from workbench.store.runs import SLUG, RunBusyError, RunRef

router = APIRouter()
CLEAR_PHRASE = "delete all"


class RunPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Annotated[str | None, Field(max_length=200)] = None
    notes: Annotated[str | None, Field(max_length=4000)] = None


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _run(request: Request, project: str, run: str) -> RunRef | JSONResponse:
    try:
        ref = request.app.state.wb.recording.store.ref(project, run)
    except PathError:
        return _error("That run does not exist", 404)
    return ref if ref is not None else _error("That run does not exist", 404)


def _busy(request: Request, ref: RunRef, action: str) -> str | None:
    wb = request.app.state.wb
    if wb.recording.is_recording(ref):
        return f"This run is still recording. Stop it before {action}."
    if wb.analysis.is_busy(ref):
        return f"This run is being analysed. Wait for that to finish before {action}."
    return None


def _changed(request: Request, change: str, runs: list[str]) -> None:
    wb = request.app.state.wb
    wb.recording.library_changed()
    wb.hub.publish("library", {"change": change, "runs": runs})


@router.get("/api/runs")
def runs(request: Request, project: str | None = None, q: Annotated[str | None, Query(max_length=200)] = None):
    if project is not None and not SLUG.fullmatch(project):
        return _error("That project does not exist", 404)
    return request.app.state.wb.recording.store.search(project, q)


@router.patch("/api/runs/{project}/{run}")
def update(request: Request, project: str, run: str, body: RunPatch):
    ref = _run(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    changes = {}
    if body.label is not None:
        changes["label"] = body.label.strip()
    if body.notes is not None:
        changes["notes"] = body.notes
    store = request.app.state.wb.recording.store
    record = store.update(ref, **changes) if changes else store.read(ref)
    if changes:
        _changed(request, "edit", [f"{project}/{run}"])
    return store.summary(ref, record)


@router.delete("/api/runs/{project}/{run}", status_code=204)
def delete(request: Request, project: str, run: str, body: Annotated[Any, Body()] = None):
    ref = _run(request, project, run)
    if isinstance(ref, JSONResponse):
        return ref
    if not (isinstance(body, dict) and body.get("confirm") is True):
        return _error("Deleting a run needs confirmation", 400)
    if reason := _busy(request, ref, "deleting it"):
        return _error(reason, 409)
    try:
        request.app.state.wb.recording.store.delete(ref)
    except RunBusyError as exc:
        return _error(str(exc), 409)
    _changed(request, "delete", [f"{project}/{run}"])
    return Response(status_code=204)


@router.post("/api/runs/clear")
def clear(request: Request, body: Annotated[Any, Body()] = None):
    body = body if isinstance(body, dict) else {}
    project = body.get("project")
    if project is not None and not (isinstance(project, str) and SLUG.fullmatch(project)):
        return _error("That project does not exist", 404)
    if body.get("confirm") != CLEAR_PHRASE:
        return _error(f'Type "{CLEAR_PHRASE}" to clear the library', 400)
    store = request.app.state.wb.recording.store
    for summary in store.search(project):
        ref = RunRef(summary["project"], summary["id"], store.root / summary["project"] / summary["id"])
        if reason := _busy(request, ref, "clearing the library"):
            return _error(reason, 409)
    try:
        removed = store.clear(project)
    except RunBusyError as exc:
        return _error(str(exc), 409)
    _changed(request, "clear", [f"{ref.project}/{ref.id}" for ref in removed])
    return {"removed": len(removed)}


@router.get("/api/disk")
def disk(request: Request):
    wb = request.app.state.wb
    by_project = usage_by_project(wb.recording.store.root)
    used = sum(by_project.values())
    cap = wb.cfg.disk_cap_bytes
    volume = shutil.disk_usage(wb.recording.store.root.parent)
    return {"cap": cap, "used": used, "free": max(0, cap - used), "volume_free": volume.free, "by_project": by_project}
