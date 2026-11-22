from fastapi import APIRouter, Request
from pydantic import ValidationError
from starlette.responses import JSONResponse, Response

from workbench.run.engine import RunError
from workbench.server.projects import ProjectError
from workbench.server.recording import MarkerRequest, RecordingError, RunRequest
from workbench.store.disk import DiskCapError

router = APIRouter()


@router.post("/api/runs")
def start(request: Request, body: RunRequest):
    wb = request.app.state.wb
    try:
        if body.timeline is not None:
            ref = wb.engine.start(body, body.timeline)
        else:
            ref = wb.recording.start(body)
            wb.engine.discard_ended()
    except RunError as exc:
        return JSONResponse({"error": str(exc)}, status_code=exc.status)
    except ProjectError as exc:
        return JSONResponse({"error": str(exc)}, status_code=exc.status)
    except (RecordingError, DiskCapError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ValidationError:
        return JSONResponse({"error": "Check the default dongle settings in the workbench config"}, status_code=422)
    return {"project": ref.project, "id": ref.id}


@router.post("/api/runs/current/stop", status_code=204)
def stop(request: Request):
    wb = request.app.state.wb
    try:
        if not wb.engine.stop_run():
            wb.recording.stop()
    except RecordingError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    return Response(status_code=204)


@router.post("/api/runs/current/markers")
def add_marker(request: Request, body: MarkerRequest):
    try:
        return request.app.state.wb.recording.add_mark(body)
    except RecordingError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@router.get("/api/runs/current")
def current(request: Request):
    return request.app.state.wb.recording.current()


@router.get("/api/dongle/defaults")
def defaults(request: Request):
    return request.app.state.wb.recording.defaults()


@router.get("/api/runs/current/live-keyups")
def live_keyups(request: Request, run: str | None = None):
    return request.app.state.wb.recording.live_keyups(run)
