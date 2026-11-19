from io import BytesIO

import segno
from fastapi import APIRouter, Request
from starlette.responses import JSONResponse, Response

from workbench import version
from workbench.secret import SecretError, rotate_token
from workbench.server.runtime import pairing_url

router = APIRouter()


@router.get("/api/health")
def health() -> dict:
    return version.describe()


@router.post("/api/token/rotate", status_code=204)
def rotate(request: Request) -> Response:
    try:
        rotate_token(request.app.state.wb.cfg.data_dir)
    except (SecretError, OSError):
        return JSONResponse({"error": "Could not rotate the pairing secret. Check it with sdr-workbench token."}, 503)
    return Response(status_code=204)


def _pairing_url(request: Request) -> str:
    wb = request.app.state.wb
    return pairing_url(wb.cfg.bind, wb.cfg.port, request.state.workbench_token)


@router.get("/api/pair")
def pair(request: Request) -> dict:
    return {"url": _pairing_url(request)}


@router.get("/api/pair.svg")
def pair_svg(request: Request) -> Response:
    output = BytesIO()
    segno.make_qr(_pairing_url(request)).save(output, kind="svg")
    return Response(output.getvalue(), media_type="image/svg+xml")
