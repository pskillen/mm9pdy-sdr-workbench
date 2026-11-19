from pathlib import Path

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse

from workbench.config import Config
from workbench.server import routes_system
from workbench.server.auth import SECURITY_HEADERS, AuthMiddleware
from workbench.server.runtime import Workbench


def create_app(cfg: Config, *, demo: bool = False, demo_iq: Path | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    wb = Workbench(cfg, demo=demo, demo_iq=demo_iq)
    app.state.wb = wb
    app.add_middleware(AuthMiddleware, bind=cfg.bind, tokens=wb.tokens)
    app.include_router(routes_system.router)

    @app.exception_handler(500)
    async def server_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"error": "The workbench could not finish the request"}, 500, headers=SECURITY_HEADERS)

    return app
