from io import BytesIO
from pathlib import Path

import segno
from fastapi import APIRouter, Request
from starlette.responses import JSONResponse, Response

from workbench import tls, version
from workbench.secret import SecretError, rotate_token
from workbench.server.runtime import pairing_public_url, pairing_url
from workbench.store.paths import PathError, inside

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


_NO_PAIRING_HERE = {"error": "Pairing is only offered on the local address: the public address needs none"}


def _pairing_url(request: Request) -> str:
    wb = request.app.state.wb
    return pairing_url(
        wb.cfg.bind,
        wb.cfg.port,
        request.state.workbench_token,
        tls=request.url.scheme == "https",
        public_url=pairing_public_url(wb.cfg.public_url, wb.cfg.auth),
    )


def _pairing_refused(request: Request) -> bool:
    """A page the gateway signed in (auth cloudflare or off) is never handed the token."""
    return request.state.workbench_token is None


@router.get("/api/pair")
def pair(request: Request) -> Response:
    if _pairing_refused(request):
        return JSONResponse(_NO_PAIRING_HERE, 403)
    cfg = request.app.state.wb.cfg
    public = {"public": True} if pairing_public_url(cfg.public_url, cfg.auth) else {}
    return JSONResponse({"url": _pairing_url(request), "auth": cfg.auth, **public})


@router.get("/api/pair.svg")
def pair_svg(request: Request) -> Response:
    if _pairing_refused(request):
        return JSONResponse(_NO_PAIRING_HERE, 403)
    output = BytesIO()
    segno.make_qr(_pairing_url(request)).save(output, kind="svg")
    return Response(output.getvalue(), media_type="image/svg+xml")


def _serves_own_tls(request: Request) -> bool:
    """Whether the browser asking sees the workbench's own certificate: never through the public address."""
    return request.app.state.wb.tls and not request.state.public


def _ca_pem(request: Request) -> bytes | None:
    """The CA certificate (never a key) when this server serves HTTPS; None when it does not or it is unreadable."""
    wb = request.app.state.wb
    if not _serves_own_tls(request):
        return None
    try:
        return inside(wb.cfg.data_dir, Path("tls/ca.pem")).read_bytes()
    except (PathError, OSError):
        return None


_NO_CA = {"error": "No certificate to download: this workbench is not serving HTTPS"}


@router.get("/api/tls")
def tls_state(request: Request) -> Response:
    if not _serves_own_tls(request):
        return JSONResponse({"on": False, "fingerprint": None, "not_after": None})
    pem = _ca_pem(request)
    if pem is None:
        return JSONResponse({"error": "Could not read the workbench certificate. Check sdr-workbench tls ca."}, 503)
    try:
        return JSONResponse({"on": True, "fingerprint": tls.fingerprint(pem), "not_after": tls.not_after(pem)})
    except ValueError:
        return JSONResponse({"error": "The workbench certificate is damaged. Run sdr-workbench tls rotate-ca."}, 503)


def _download(request: Request, der: bool) -> Response:
    if not _serves_own_tls(request):
        return JSONResponse(_NO_CA, 404)
    pem = _ca_pem(request)
    if pem is None:
        return JSONResponse({"error": "Could not read the workbench certificate. Check sdr-workbench tls ca."}, 503)
    headers = {"Cache-Control": "no-store"}
    if not der:
        headers["Content-Disposition"] = 'attachment; filename="sdr-workbench-ca.pem"'
        return Response(pem, media_type="application/x-pem-file", headers=headers)
    try:
        body = tls.to_der(pem)
    except ValueError:
        return JSONResponse({"error": "The workbench certificate is damaged. Run sdr-workbench tls rotate-ca."}, 503)
    headers["Content-Disposition"] = 'attachment; filename="sdr-workbench-ca.crt"'
    return Response(body, media_type="application/x-x509-ca-cert", headers=headers)


@router.get("/api/tls/ca.pem")
def ca_pem(request: Request) -> Response:
    return _download(request, der=False)


@router.get("/api/tls/ca.crt")
def ca_crt(request: Request) -> Response:
    return _download(request, der=True)
