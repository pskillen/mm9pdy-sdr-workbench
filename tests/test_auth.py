import re
from html import escape, unescape
from importlib.util import find_spec
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from workbench.config import Config
from workbench.secret import rotate_token
from workbench.server.app import create_app
from workbench.server.auth import SECURITY_HEADERS

# Match Uvicorn's loop on Linux. uvloop uses eventfd for the TestClient portal's
# thread wakeups, which also works in the socket-restricted build environment.
_BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(data_dir=tmp_path))

    @app.websocket("/ws-test")
    async def socket_route(socket: WebSocket):
        await socket.accept()
        await socket.send_text("paired")
        await socket.close()

    return TestClient(app, base_url="http://127.0.0.1:8766", follow_redirects=False, backend_options=_BACKEND_OPTIONS)


@pytest.fixture
def token(client):
    return client.app.state.wb.tokens.current()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _pair(client, token):
    return client.get(f"/api/health?keep=first&t={token}&keep=second")


def test_health_requires_token(client, token):
    response = client.get("/api/health")
    assert response.status_code == 401
    assert response.json() == {"error": "Not paired: open the pairing link from `sdr-workbench pair`"}
    authorized = client.get("/api/health", headers=_bearer(token))
    assert authorized.status_code == 200
    assert set(authorized.json()) == {"version", "git_sha"}


def test_pairing_cookie_and_confirmation_page(client, token):
    response = _pair(client, token)
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/html")
    assert response.headers["Cache-Control"] == "no-store"
    assert "Location" not in response.headers
    refresh = re.search(r'<meta http-equiv="refresh" content="0;url=([^"]+)">', response.text)
    assert refresh is not None
    url = unescape(refresh[1])
    destination = urlsplit(url)
    assert destination.path == "/api/health"
    assert parse_qs(destination.query) == {"keep": ["first", "second"]}
    assert refresh[1] == escape(url)
    assert f'<a href="{escape(url)}">Paired. Continue</a>' in response.text
    assert token not in response.text
    cookie = response.headers["Set-Cookie"]
    assert cookie.startswith("wb=")
    for attribute in ("HttpOnly", "Path=/", "SameSite=strict"):
        assert attribute in cookie
    assert client.get(url).status_code == 200


def test_pairing_preserves_escaped_path_and_removes_token(client, token):
    response = client.get(f"/a%2Fb%3Fc%23d?t={token}")
    assert response.status_code == 200
    assert 'content="0;url=http://127.0.0.1:8766/a%2Fb%3Fc%23d"' in response.text


def test_wrong_or_duplicate_pairing_token_is_rejected_even_with_valid_bearer(client, token):
    for query in ("t=wrong", f"t={token}&t={token}"):
        assert client.get(f"/api/health?{query}", headers=_bearer(token)).status_code == 401


@pytest.mark.parametrize("host", ["other.example:8766", "127.0.0.1.example", "localhost:evil"])
def test_bad_host_is_rejected_before_authentication(client, token, host):
    assert client.get("/api/health", headers={"Host": host, **_bearer(token)}).status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "LocalHost:8766"])
def test_loopback_hosts_with_optional_port(client, token, host):
    assert client.get("/api/health", headers={"Host": host, **_bearer(token)}).status_code == 200


def test_named_ipv6_host(tmp_path):
    app = create_app(Config(bind="fd00::2", port=9000, data_dir=tmp_path))
    client = TestClient(app, base_url="http://[fd00::2]:9000", backend_options=_BACKEND_OPTIONS)
    response = client.get("/api/pair", headers=_bearer(app.state.wb.tokens.current()))
    assert response.status_code == 200
    assert response.json()["url"].startswith("http://[fd00::2]:9000/")


@pytest.mark.parametrize("origin", [None, "http://foreign.example:8766", "http://127.0.0.1:1", "null"])
def test_cookie_write_requires_matching_origin(client, token, origin):
    assert _pair(client, token).status_code == 200
    headers = {"Origin": origin} if origin is not None else {}
    assert client.post("/api/token/rotate", headers=headers).status_code == 403


def test_cookie_rotation_invalidates_old_cookie_and_bearer(client, token):
    _pair(client, token)
    assert client.post("/api/token/rotate", headers={"Origin": "http://127.0.0.1:8766"}).status_code == 204
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers=_bearer(token)).status_code == 401
    new_token = client.app.state.wb.tokens.current()
    assert client.get("/api/health", headers=_bearer(new_token)).status_code == 200


def test_external_rotation_is_seen_next_request(client, token, tmp_path):
    _pair(client, token)
    rotate_token(tmp_path)
    assert client.get("/api/health").status_code == 401


def test_bearer_post_needs_no_origin(client, token):
    assert client.post("/api/token/rotate", headers=_bearer(token)).status_code == 204


def test_preflight_denied_even_with_bearer(client, token):
    response = client.options(
        "/api/token/rotate",
        headers={**_bearer(token), "Origin": "http://foreign.example", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 403
    assert "Access-Control-Allow-Origin" not in response.headers


def test_security_headers_on_success_and_error_responses(client, token):
    responses = [
        client.get("/api/health"),
        client.get("/api/health", headers={"Host": "example.org"}),
        _pair(client, token),
        client.get("/api/health", headers=_bearer(token)),
        client.get("/missing", headers=_bearer(token)),
    ]
    for response in responses:
        for header, value in SECURITY_HEADERS.items():
            assert response.headers[header] == value


def test_pair_url_and_svg(client, token):
    assert client.get("/api/pair").status_code == 401
    assert client.get("/api/pair.svg").status_code == 401
    pair = client.get("/api/pair", headers=_bearer(token))
    assert pair.json() == {"url": f"http://127.0.0.1:8766/?t={token}", "auth": "token"}
    svg = client.get("/api/pair.svg", headers=_bearer(token))
    assert svg.status_code == 200
    assert svg.headers["Content-Type"] == "image/svg+xml"
    assert "<svg " in svg.text


def test_websocket_checks_token_host_and_cookie_origin(client, token):
    url = "ws://127.0.0.1:8766/ws-test"
    for target, headers, status in (
        (url, {}, 401),
        (url + f"?t={token}", {}, 401),
        ("ws://foreign.example/ws-test", _bearer(token), 400),
    ):
        with pytest.raises(WebSocketDenialResponse) as denial, client.websocket_connect(target, headers=headers):
            pytest.fail("upgrade should have been denied")
        assert denial.value.status_code == status
        assert denial.value.headers["X-Frame-Options"] == "DENY"

    with client.websocket_connect(url, headers=_bearer(token)) as socket:
        assert socket.receive_text() == "paired"

    _pair(client, token)
    with pytest.raises(WebSocketDenialResponse) as denial, client.websocket_connect(url):
        pytest.fail("upgrade should have been denied")
    assert denial.value.status_code == 403

    with client.websocket_connect(url, headers={"Origin": "http://127.0.0.1:8766"}) as socket:
        assert socket.receive_text() == "paired"


def _tls_client(tmp_path, *, on=True, scheme="https"):
    from workbench import tls

    if on:
        tls.ensure(tmp_path, "127.0.0.1")
    app = create_app(Config(data_dir=tmp_path))
    app.state.wb.tls = on
    client = TestClient(
        app, base_url=f"{scheme}://127.0.0.1:8766", follow_redirects=False, backend_options=_BACKEND_OPTIONS
    )
    return client, app.state.wb.tokens.current()


def test_pairing_over_https_sets_a_secure_cookie(tmp_path):
    client, token = _tls_client(tmp_path)
    response = client.get(f"/?t={token}")
    assert "Secure" in response.headers["Set-Cookie"]
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert 'content="0;url=https://127.0.0.1:8766/"' in response.text


def test_pairing_over_http_has_no_secure_attribute(client, token):
    assert "Secure" not in _pair(client, token).headers["Set-Cookie"]


def test_pair_link_follows_the_scheme_of_the_request(tmp_path):
    client, token = _tls_client(tmp_path)
    assert client.get("/api/pair", headers=_bearer(token)).json()["url"].startswith("https://127.0.0.1:8766/?t=")
    plain, plain_token = _tls_client(tmp_path / "plain", on=False, scheme="http")
    assert plain.get("/api/pair", headers=_bearer(plain_token)).json()["url"].startswith("http://127.0.0.1:8766/?t=")


@pytest.mark.parametrize("path", ["/api/tls", "/api/tls/ca.pem", "/api/tls/ca.crt"])
def test_tls_routes_need_the_token(tmp_path, path):
    client, _ = _tls_client(tmp_path)
    assert client.get(path).status_code == 401


def test_tls_state_and_downloads_when_on(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    from workbench import tls

    client, token = _tls_client(tmp_path)
    pem = (tmp_path / "tls" / "ca.pem").read_bytes()
    state = client.get("/api/tls", headers=_bearer(token)).json()
    assert state == {"on": True, "fingerprint": tls.fingerprint(pem), "not_after": tls.not_after(pem)}

    response = client.get("/api/tls/ca.pem", headers=_bearer(token))
    assert response.status_code == 200
    assert response.content == pem
    assert response.headers["Content-Type"] == "application/x-pem-file"
    assert response.headers["Content-Disposition"] == 'attachment; filename="sdr-workbench-ca.pem"'
    assert response.headers["Cache-Control"] == "no-store"

    der = client.get("/api/tls/ca.crt", headers=_bearer(token))
    assert der.headers["Content-Type"] == "application/x-x509-ca-cert"
    assert der.headers["Content-Disposition"] == 'attachment; filename="sdr-workbench-ca.crt"'
    assert x509.load_der_x509_certificate(der.content).public_bytes(serialization.Encoding.PEM) == pem
    assert b"PRIVATE" not in response.content + der.content


def test_tls_routes_when_off(tmp_path):
    client, token = _tls_client(tmp_path, on=False, scheme="http")
    assert client.get("/api/tls", headers=_bearer(token)).json() == {
        "on": False,
        "fingerprint": None,
        "not_after": None,
    }
    for path in ("/api/tls/ca.pem", "/api/tls/ca.crt"):
        assert client.get(path, headers=_bearer(token)).status_code == 404


def test_no_route_serves_a_key(tmp_path):
    client, token = _tls_client(tmp_path)
    for path in ("/api/tls/ca-key.pem", "/api/tls/server-key.pem", "/api/tls/../tls/ca-key.pem"):
        assert b"PRIVATE" not in client.get(path, headers=_bearer(token)).content
