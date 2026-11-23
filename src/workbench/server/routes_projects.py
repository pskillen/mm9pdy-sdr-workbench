from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.responses import HTMLResponse, JSONResponse

from workbench.server.projects import ProjectError

router = APIRouter()


class SelectRequest(BaseModel):
    id: str


def _refused(error: ProjectError) -> JSONResponse:
    return JSONResponse({"error": str(error)}, status_code=error.status)


@router.get("/api/projects")
def list_projects(request: Request):
    return request.app.state.wb.projects.list()


@router.post("/api/projects/rescan")
def rescan_projects(request: Request):
    """Read the registered project folders again, so a project added since the server started shows up."""
    try:
        return request.app.state.wb.recording.rescan_projects()
    except ProjectError as error:
        return _refused(error)


@router.post("/api/projects/current")
def select_project(request: Request, body: SelectRequest):
    try:
        return request.app.state.wb.recording.select_project(body.id)
    except ProjectError as error:
        return _refused(error)


@router.get("/api/projects/{project_id}")
def project_detail(request: Request, project_id: str):
    try:
        return request.app.state.wb.projects.detail(project_id)
    except ProjectError as error:
        return _refused(error)


@router.get("/api/projects/{project_id}/doc")
def project_doc(request: Request, project_id: str, path: str | None = None, builtin: str | None = None):
    """A Markdown file as an HTML fragment: `?path=<relative .md in the project>` or `?builtin=<analyser name>`."""
    if (path is None) == (builtin is None):
        return JSONResponse({"error": "Give either path or builtin"}, status_code=400)
    try:
        return HTMLResponse(request.app.state.wb.projects.doc(project_id, path, builtin))
    except ProjectError as error:
        return _refused(error)
