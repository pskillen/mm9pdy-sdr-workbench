"""A route may set the strict image policy for its file; it cannot weaken the app-wide one."""

import pytest
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from workbench.config import Config
from workbench.server.app import create_app
from workbench.server.auth import SECURITY_HEADERS, STRICT_CSP


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(data_dir=tmp_path))

    @app.get("/api/test-strict")
    def strict():
        return PlainTextResponse("x", headers={"Content-Security-Policy": STRICT_CSP})

    @app.get("/api/test-weak")
    def weak():
        return PlainTextResponse("x", headers={"Content-Security-Policy": "default-src *"})

    @app.get("/api/test-prefix")
    def prefix():
        return PlainTextResponse("x", headers={"Content-Security-Policy": STRICT_CSP + "; script-src *"})

    return TestClient(app, base_url="http://127.0.0.1:8766")


def _get(client, path):
    return client.get(path, headers={"Authorization": f"Bearer {client.app.state.wb.tokens.current()}"})


def test_the_strict_policy_is_kept_exactly(client):
    assert _get(client, "/api/test-strict").headers["content-security-policy"] == STRICT_CSP


@pytest.mark.parametrize("path", ["/api/test-weak", "/api/test-prefix"])
def test_any_other_policy_a_route_sets_is_replaced_by_the_apps(client, path):
    assert _get(client, path).headers["content-security-policy"] == SECURITY_HEADERS["Content-Security-Policy"]
