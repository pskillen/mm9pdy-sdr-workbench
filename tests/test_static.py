import json
import re
from base64 import b64encode
from hashlib import sha256
from importlib.util import find_spec

from fastapi.testclient import TestClient

from workbench.config import Config
from workbench.server.app import create_app
from workbench.server.auth import SECURITY_HEADERS

_DEFAULT_POLICY = SECURITY_HEADERS["Content-Security-Policy"]


def _client(tmp_path):
    app = create_app(Config(data_dir=tmp_path / "data"))
    return TestClient(
        app, base_url="http://127.0.0.1:49152", backend_options={"use_uvloop": find_spec("uvloop") is not None}
    )


def test_import_map_hash_applies_only_to_authenticated_shell(tmp_path):
    client = _client(tmp_path)
    assert client.get("/").status_code == 401
    assert client.get("/static/app.js").status_code == 401

    token = client.app.state.wb.tokens.current()
    pairing = client.get("/", params={"t": token})
    assert pairing.status_code == 200
    assert "Paired. Continue" in pairing.text
    assert pairing.headers["Content-Security-Policy"] == _DEFAULT_POLICY

    page = client.get("/")
    assert page.status_code == 200
    match = re.search(rb'<script type="importmap">(.*?)</script>', page.content, re.DOTALL)
    assert match is not None
    digest = b64encode(sha256(match[1]).digest()).decode("ascii")
    policy = page.headers["Content-Security-Policy"]
    assert f"script-src 'self' 'sha256-{digest}';" in policy
    assert "unsafe-inline" not in policy

    imports = json.loads(match[1])["imports"]
    assert set(imports) == {"preact", "preact/hooks", "htm", "@preact/signals", "@preact/signals-core"}
    for asset in ["/static/app.js", "/static/styles.css", *imports.values()]:
        response = client.get(asset)
        assert response.status_code == 200
        mime = response.headers["Content-Type"]
        assert mime.startswith("text/css") if asset.endswith(".css") else "javascript" in mime
        assert response.headers["Cache-Control"] == "no-cache"
        assert response.headers["Content-Security-Policy"] == _DEFAULT_POLICY


def test_static_denies_escape_and_directories(tmp_path, monkeypatch):
    web = tmp_path / "web"
    web.mkdir()
    (web / "styles.css").write_text("body { color: black; }")
    outside = tmp_path / "outside.js"
    outside.write_text("secret")
    (web / "shortcut.js").symlink_to(outside)
    (web / "index.html").symlink_to(outside)
    (web / "favicon.svg").symlink_to(outside)
    monkeypatch.setenv("WORKBENCH_WEB_DIR", str(web))

    client = _client(tmp_path)
    headers = {"Authorization": f"Bearer {client.app.state.wb.tokens.current()}"}
    assert client.get("/static/styles.css", headers=headers).status_code == 200
    for path in (
        "/",
        "/favicon.ico",
        "/static/",
        "/static/index.html",
        "/static/%2e%2e/outside.js",
        "/static/shortcut.js",
    ):
        response = client.get(path, headers=headers)
        assert response.status_code == 404
        assert "secret" not in response.text


def test_pairing_page_links_to_authenticated_favicon(tmp_path):
    client = _client(tmp_path)
    assert client.get("/favicon.ico").status_code == 401

    token = client.app.state.wb.tokens.current()
    pairing = client.get("/", params={"t": token})
    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 200
    assert favicon.headers["Content-Type"] == "image/svg+xml"
    assert favicon.content == client.get("/static/favicon.svg").content
    assert '<link rel="icon" href="/favicon.ico">' in pairing.text
