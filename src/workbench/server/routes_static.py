import os
import re
from base64 import b64encode
from hashlib import sha256
from pathlib import Path

from fastapi import APIRouter, Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse

from workbench.store.paths import inside

_IMPORT_MAP = re.compile(r'<script\s+type="importmap"\s*>(.*?)</script>', re.DOTALL)


def _web_dir() -> Path:
    override = os.environ.get("WORKBENCH_WEB_DIR")
    if override:
        return Path(override).resolve()
    source = Path(__file__).resolve()
    checkout = source.parents[3] / "web"
    packaged = source.parents[1] / "web"
    return packaged if packaged.is_dir() else checkout


def _missing() -> JSONResponse:
    return JSONResponse({"error": "Page or file not found"}, status_code=404)


def create_router() -> APIRouter:
    router = APIRouter()
    root = _web_dir()
    try:
        page = inside(root, Path("index.html")).read_text(encoding="utf-8")
    except (OSError, ValueError, RuntimeError):
        page = None
    match = _IMPORT_MAP.search(page) if page is not None else None
    digest = b64encode(sha256(match[1].encode()).digest()).decode("ascii") if match else None

    @router.get("/")
    async def index(request: Request):
        if page is None:
            return _missing()
        request.state.import_map_hash = digest
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    def serve_file(path: str, *, media_type: str | None = None):
        # The page is served at /, where its import map is authorised.
        try:
            file = inside(root, Path(path))
            if file == root / "index.html" or path == "index.html" or not file.is_file():
                return _missing()
        except (OSError, ValueError, RuntimeError):
            return _missing()
        headers = {"Cache-Control": "no-cache"} if file.suffix in {".js", ".mjs", ".css"} else None
        return FileResponse(file, headers=headers, media_type=media_type)

    @router.get("/favicon.ico")
    def favicon():
        return serve_file("favicon.svg", media_type="image/svg+xml")

    @router.get("/static/{path:path}")
    def static(path: str):
        return serve_file(path)

    return router
