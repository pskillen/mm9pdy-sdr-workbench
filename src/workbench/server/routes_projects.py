from fastapi import APIRouter, Request
from pydantic import BaseModel
from starlette.responses import JSONResponse

from workbench.server.projects import ProjectError

router = APIRouter()


class SelectRequest(BaseModel):
    id: str


def _refused(error: ProjectError) -> JSONResponse:
    return JSONResponse({"error": str(error)}, status_code=error.status)


@router.get("/api/projects")
def list_projects(request: Request):
    return request.app.state.wb.projects.list()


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
