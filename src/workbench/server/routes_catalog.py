"""The catalog page's data: what a project author can use, generated from the code (see `server.catalog`)."""

from fastapi import APIRouter
from starlette.responses import Response

from workbench.server import catalog

router = APIRouter()


@router.get("/api/catalog")
def read_catalog() -> dict:
    return catalog.build()


@router.get("/api/catalog/results-schema.json")
def results_schema() -> Response:
    return Response(
        catalog.results_schema_text(),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="results-1.json"'},
    )
