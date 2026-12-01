from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from workbench.cloudflare_access import CloudflareAccess, KeyFetcher
from workbench.config import Config
from workbench.public_url import parse_public_url
from workbench.server import (
    routes_catalog,
    routes_library,
    routes_projects,
    routes_results,
    routes_runs,
    routes_shots,
    routes_static,
    routes_steps,
    routes_system,
    routes_ws,
)
from workbench.server.auth import SECURITY_HEADERS, AuthMiddleware
from workbench.server.runtime import Workbench


def create_app(
    cfg: Config,
    *,
    demo: bool = False,
    demo_iq: Path | None = None,
    demo_scenario: Path | None = None,
    access_keys: KeyFetcher | None = None,  # tests: the Cloudflare Access key source, instead of the network
) -> FastAPI:
    wb = Workbench(cfg, demo=demo, demo_iq=demo_iq, demo_scenario=demo_scenario)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with wb.hub.running():
            wb.projects.startup()
            await run_in_threadpool(wb.recording.startup)
            wb.engine.startup()
            wb.analysis.start()
            wb.projects.start_watching()
            try:
                yield
            finally:
                await run_in_threadpool(wb.engine.shutdown)
                await run_in_threadpool(wb.actions.shutdown)
                await run_in_threadpool(wb.reader_lane.shutdown)
                await run_in_threadpool(wb.projects.shutdown)
                await run_in_threadpool(wb.recording.shutdown)
                await run_in_threadpool(wb.analysis.shutdown)

    # No slash redirects: Starlette builds them without the base path a reverse proxy has stripped.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False, lifespan=lifespan)
    app.state.wb = wb
    public = parse_public_url(cfg.public_url) if cfg.public_url else None
    access = None
    if cfg.auth == "cloudflare":
        access = CloudflareAccess(cfg.cloudflare["team"], cfg.cloudflare["aud"], fetch=access_keys)
    app.add_middleware(
        AuthMiddleware,
        bind=cfg.bind,
        tokens=wb.tokens,
        public=public,
        auth=cfg.auth,
        access=access,
        cookie_days=cfg.cookie_days,
    )
    app.include_router(routes_system.router)
    app.include_router(routes_shots.router)  # before routes_steps: see its docstring
    app.include_router(routes_steps.router)
    app.include_router(routes_runs.router)
    app.include_router(routes_projects.router)
    app.include_router(routes_catalog.router)
    app.include_router(routes_library.router)
    app.include_router(routes_results.router)
    app.include_router(routes_ws.router)
    app.include_router(routes_static.create_router())

    @app.exception_handler(500)
    async def server_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"error": "The workbench could not finish the request"}, 500, headers=SECURITY_HEADERS)

    return app
