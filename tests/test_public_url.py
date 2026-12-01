"""`public_url`: a reverse proxy serves the workbench over HTTPS under a base path that it strips."""

import json
import re
from html import unescape
from importlib.util import find_spec
from pathlib import Path

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from workbench.cli import main
from workbench.config import Config, ConfigError, load_config
from workbench.public_url import parse_public_url
from workbench.server.app import create_app

_BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}
PUBLIC = "https://wb.example.test/sdr/"
HOST = "wb.example.test"
ORIGIN = "https://wb.example.test"


def _client(tmp_path, *, public_url: str | None = PUBLIC, tls: bool = False) -> TestClient:
    app = create_app(Config(data_dir=tmp_path, public_url=public_url))
    app.state.wb.tls = tls

    @app.websocket("/ws-test")
    async def socket_route(socket: WebSocket):
        await socket.accept()
        await socket.send_text("paired")
        await socket.close()

    # What the app sees behind the proxy: plain HTTP, the base path already stripped, the public name in Host.
    return TestClient(app, base_url=f"http://{HOST}", follow_redirects=False, backend_options=_BACKEND_OPTIONS)


def _token(client) -> str:
    return client.app.state.wb.tokens.current()


def _cookie(client) -> dict:
    set_cookie = client.get(f"/?t={_token(client)}").headers["Set-Cookie"]
    client.cookies.clear()
    return {"Cookie": set_cookie.split(";")[0]}


@pytest.mark.parametrize(
    ("given", "normalised"),
    [
        ("https://wb.example.test/sdr", "https://wb.example.test/sdr/"),
        ("https://WB.Example.Test:443/sdr/", "https://wb.example.test/sdr/"),
        ("https://wb.example.test", "https://wb.example.test/"),
        ("https://wb.example.test:8443/a/b/", "https://wb.example.test:8443/a/b/"),
    ],
)
def test_the_public_url_is_normalised(tmp_path, given, normalised):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"public_url": given}), encoding="utf-8")
    assert load_config(config).public_url == normalised


@pytest.mark.parametrize(
    "bad",
    [
        "",
        5,
        "http://wb.example.test/sdr/",
        "wb.example.test/sdr/",
        "https:///sdr/",
        "https://localhost/sdr/",
        "https://a.localhost/",
        "https://127.0.0.1/sdr/",
        "https://192.168.1.20/",
        "https://[::1]/",
        "https://user@wb.example.test/",
        "https://*.example.test/",
        "https://wb.example.test:0/",
        "https://wb.example.test:99999/",
        "https://wb.example.test/sdr/?x=1",
        "https://wb.example.test/sdr/#x",
        "https://wb.example.test/../",
        "https://wb.example.test//sdr/",
        "https://wb.example.test/s;dr/",
        'https://wb.example.test/s"dr/',
        "https://wb.example.test/s dr/",
    ],
)
def test_a_public_url_that_is_not_an_https_name_is_refused(tmp_path, bad):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"public_url": bad}), encoding="utf-8")
    with pytest.raises(ConfigError, match="public_url must be an https"):
        load_config(config)


@pytest.mark.parametrize("host", [HOST, "WB.Example.Test", f"{HOST}:443", "127.0.0.1:9701", "localhost"])
def test_the_public_host_is_accepted_beside_the_local_ones(tmp_path, host):
    client = _client(tmp_path)
    headers = {"Host": host, "Authorization": f"Bearer {_token(client)}"}
    assert client.get("/api/health", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "host", ["other.example.test", f"{HOST}:8443", f"{HOST}.evil.test", f"evil.{HOST}", f"{HOST}:443:1", f"{HOST}."]
)
def test_every_other_host_is_still_refused(tmp_path, host):
    client = _client(tmp_path)
    headers = {"Host": host, "Authorization": f"Bearer {_token(client)}"}
    assert client.get("/api/health", headers=headers).status_code == 400


def test_without_a_public_url_the_name_is_refused(tmp_path):
    client = _client(tmp_path, public_url=None)
    assert client.get("/api/health", headers={"Authorization": f"Bearer {_token(client)}"}).status_code == 400


def test_the_public_host_still_needs_the_token(tmp_path):
    client = _client(tmp_path)
    assert client.get("/api/health").status_code == 401
    assert client.get("/?t=wrong").status_code == 401


def test_pairing_on_the_public_host_scopes_the_cookie_and_returns_to_the_base_path(tmp_path):
    client = _client(tmp_path)
    response = client.get(f"/?t={_token(client)}&keep=1")
    cookie = response.headers["Set-Cookie"]
    for attribute in ("HttpOnly", "Path=/sdr/;", "SameSite=strict", "Secure"):
        assert attribute in cookie
    refresh = re.search(r'content="0;url=([^"]+)"', response.text)
    assert unescape(refresh[1]) == f"{PUBLIC}?keep=1"
    assert '<link rel="icon" href="/sdr/favicon.ico">' in response.text


def test_pairing_on_loopback_is_unchanged_when_a_public_url_is_set(tmp_path):
    client = _client(tmp_path)
    response = client.get(f"/?t={_token(client)}", headers={"Host": "127.0.0.1:9701"})
    cookie = response.headers["Set-Cookie"]
    assert "Path=/;" in cookie
    assert "Secure" not in cookie
    assert 'content="0;url=http://127.0.0.1:9701/"' in response.text
    assert '<link rel="icon" href="/favicon.ico">' in response.text


@pytest.mark.parametrize("origin", [None, f"http://{HOST}", "https://other.example.test", "http://127.0.0.1:9701"])
def test_a_public_write_needs_the_public_origin(tmp_path, origin):
    client = _client(tmp_path)
    headers = _cookie(client) | ({"Origin": origin} if origin else {})
    assert client.post("/api/token/rotate", headers=headers).status_code == 403
    with (
        pytest.raises(WebSocketDenialResponse) as denial,
        client.websocket_connect(f"ws://{HOST}/ws-test", headers=headers),
    ):
        pytest.fail("upgrade should have been denied")
    assert denial.value.status_code == 403


def test_the_public_origin_may_write_and_open_the_socket(tmp_path):
    client = _client(tmp_path)
    headers = _cookie(client) | {"Origin": ORIGIN}
    with client.websocket_connect(f"ws://{HOST}/ws-test", headers=headers) as socket:
        assert socket.receive_text() == "paired"
    assert client.post("/api/token/rotate", headers=headers).status_code == 204


def test_the_public_origin_is_no_good_for_a_local_host(tmp_path):
    client = _client(tmp_path)
    headers = _cookie(client) | {"Origin": ORIGIN, "Host": "127.0.0.1:9701"}
    assert client.post("/api/token/rotate", headers=headers).status_code == 403


def test_the_pairing_link_and_code_use_the_public_url(tmp_path):
    client = _client(tmp_path)
    for host in (HOST, "127.0.0.1:9701"):
        headers = {"Host": host, "Authorization": f"Bearer {_token(client)}"}
        assert client.get("/api/pair", headers=headers).json() == {
            "url": f"{PUBLIC}?t={_token(client)}",
            "auth": "token",
            "public": True,
        }
        assert "<svg " in client.get("/api/pair.svg", headers=headers).text


def test_no_slash_redirect_leaves_the_base_path(tmp_path):
    client = _client(tmp_path)
    response = client.get("/api/runs/", headers={"Authorization": f"Bearer {_token(client)}"})
    assert response.status_code == 404
    assert "Location" not in response.headers


def test_the_public_page_is_never_offered_the_lan_certificate(tmp_path):
    from workbench import tls

    tls.ensure(tmp_path, "127.0.0.1")
    client = _client(tmp_path, tls=True)
    auth = {"Authorization": f"Bearer {_token(client)}"}
    assert client.get("/api/tls", headers=auth).json()["on"] is False
    assert client.get("/api/tls/ca.pem", headers=auth).status_code == 404
    assert client.get("/api/tls", headers=auth | {"Host": "127.0.0.1"}).json()["on"] is True


def _args(tmp_path, *args):
    return ["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), *args]


def test_the_cli_pairs_at_the_public_url(tmp_path, capsys):
    (tmp_path / "config.json").write_text(json.dumps({"public_url": PUBLIC}), encoding="utf-8")
    assert main(_args(tmp_path, "pair", "--json")) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["url"] == f"{PUBLIC}?t={payload['token']}"
    assert "LAN is off" not in captured.err


def test_the_cli_follows_the_live_server_not_a_later_config_edit(tmp_path, capsys, monkeypatch):
    from workbench.server import runtime

    state = {"host": "127.0.0.1", "port": 9701, "tls": False, "public_url": None}
    monkeypatch.setattr(runtime, "_live_state", lambda data_dir: state)
    (tmp_path / "config.json").write_text(json.dumps({"public_url": PUBLIC}), encoding="utf-8")
    assert main(_args(tmp_path, "pair", "--json")) == 0
    assert json.loads(capsys.readouterr().out)["url"].startswith("http://127.0.0.1:9701/?t=")
    state["public_url"] = "https://live.example.test/x/"
    assert main(_args(tmp_path, "pair", "--json")) == 0
    assert json.loads(capsys.readouterr().out)["url"].startswith("https://live.example.test/x/?t=")


def test_a_public_url_does_not_allow_listening_on_a_public_address(tmp_path, capsys):
    (tmp_path / "config.json").write_text(json.dumps({"public_url": PUBLIC}), encoding="utf-8")
    for address in ("0.0.0.0", "8.8.8.8"):
        assert main(_args(tmp_path, "serve", "--lan", address, "--port", "0")) == 2
        assert "Refusing to listen" in capsys.readouterr().err


def test_parse_keeps_the_port_a_browser_would_send():
    public = parse_public_url("https://wb.example.test:8443/sdr/")
    assert public.origin == "https://wb.example.test:8443"
    assert public.serves("wb.example.test:8443")
    assert not public.serves("wb.example.test")


def test_the_web_ui_names_no_root_absolute_url():
    """The page may live under a base path, so every URL it asks for is relative to the page."""
    web = Path(__file__).resolve().parents[1] / "web"
    root_absolute = re.compile(r"""["'`(=]/(?:api|static|favicon)""")
    found = [
        f"{path.relative_to(web)}:{number}: {line.strip()}"
        for path in sorted(web.rglob("*"))
        if path.suffix in {".js", ".html", ".css", ".svg"}
        and "vendor" not in path.parts
        and path.name != "id-model.js"  # the API paths in a copied reference are text for an agent
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if root_absolute.search(line)
    ]
    assert found == []
