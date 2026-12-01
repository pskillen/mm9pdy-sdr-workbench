"""`auth`: how a request to the public address proves who it is (token, Cloudflare Access, or off).

No network: the Cloudflare Access keys come from an RSA key made here, through the app's key-source hook.
"""

import base64
import json
import logging
import time
from importlib.util import find_spec

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from workbench.cli import main
from workbench.cloudflare_access import CloudflareAccess
from workbench.config import Config, ConfigError, load_config
from workbench.server.app import create_app

_BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}
PUBLIC = "https://wb.example.test/sdr/"
HOST = "wb.example.test"
ORIGIN = "https://wb.example.test"
TEAM = "bench"
ISSUER = "https://bench.cloudflareaccess.com"
AUD = "a" * 64
JWT_HEADER = "Cf-Access-Jwt-Assertion"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int(value: int) -> str:
    return _b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwks(*pairs) -> dict:
    keys = []
    for kid, key in pairs:
        numbers = key.public_key().public_numbers()
        keys.append({"kty": "RSA", "alg": "RS256", "kid": kid, "n": _int(numbers.n), "e": _int(numbers.e)})
    return {"keys": keys}


def _jwt(key, *, kid="k1", **overrides) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": [AUD], "exp": now + 600, "nbf": now - 10, "iat": now - 10, "email": "op@x.test"}
    claims.update(overrides)
    claims = {name: value for name, value in claims.items() if value is not None}
    signing = (
        f"{_b64(json.dumps({'alg': 'RS256', 'kid': kid, 'typ': 'JWT'}).encode())}.{_b64(json.dumps(claims).encode())}"
    )
    signature = key.sign(signing.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing}.{_b64(signature)}"


class FakeKeys:
    """The team's certs endpoint, counting fetches."""

    def __init__(self, document=None):
        self.document = document
        self.calls = 0

    def __call__(self) -> dict:
        self.calls += 1
        if self.document is None:
            raise OSError("unreachable")
        return self.document


def _client(tmp_path, auth="cloudflare", keys=None, **cfg) -> TestClient:
    cloudflare = {"team": TEAM, "aud": AUD} if auth == "cloudflare" else {}
    config = Config(data_dir=tmp_path, public_url=PUBLIC, auth=auth, cloudflare=cloudflare, **cfg)
    app = create_app(config, access_keys=keys)
    return TestClient(app, base_url=f"http://{HOST}", follow_redirects=False, backend_options=_BACKEND_OPTIONS)


def _token(client) -> str:
    return client.app.state.wb.tokens.current()


@pytest.fixture
def keys(signing_key):
    return FakeKeys(_jwks(("k1", signing_key)))


@pytest.fixture
def cf(tmp_path, keys):
    return _client(tmp_path, keys=keys)


# --- cloudflare ---


def test_a_valid_access_token_admits_a_public_request(cf, signing_key, keys):
    response = cf.get("/api/health", headers={JWT_HEADER: _jwt(signing_key)})
    assert response.status_code == 200
    assert cf.get("/api/health", headers={JWT_HEADER: _jwt(signing_key)}).status_code == 200
    assert keys.calls == 1  # cached


def test_without_the_header_a_public_request_is_refused(cf):
    response = cf.get("/api/health")
    assert response.status_code == 401
    assert "Cloudflare Access" in response.json()["error"]


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://other.cloudflareaccess.com"},
        {"exp": int(time.time()) - 120},
        {"exp": None},
        {"nbf": int(time.time()) + 600},
    ],
    ids=["wrong-iss", "expired", "no-exp", "not-yet"],
)
def test_a_token_with_bad_claims_is_refused(cf, signing_key, claims):
    response = cf.get("/api/health", headers={JWT_HEADER: _jwt(signing_key, **claims)})
    assert response.status_code == 401
    assert response.json() == {"error": "Not signed in through Cloudflare Access: reload the page to sign in"}


def test_a_bad_signature_or_garbage_is_refused(cf, other_key):
    assert cf.get("/api/health", headers={JWT_HEADER: _jwt(other_key)}).status_code == 401
    for garbage in ("x", "a.b.c", "....", _jwt(other_key)[:-5]):
        assert cf.get("/api/health", headers={JWT_HEADER: garbage}).status_code == 401


def test_a_wrong_audience_is_refused_and_named_once_in_the_log(cf, signing_key, caplog):
    caplog.set_level(logging.WARNING, logger="workbench.auth")
    for _ in range(3):
        token = _jwt(signing_key, aud=["b" * 64])
        response = cf.get("/api/health", headers={JWT_HEADER: token})
        assert response.status_code == 401
        assert token not in response.text
    warnings = [record.getMessage() for record in caplog.records if record.name == "workbench.auth"]
    assert len(warnings) == 1
    assert "b" * 64 in warnings[0]
    assert "op@x.test" not in warnings[0]


def test_an_unknown_key_id_within_the_minute_does_not_refetch(tmp_path, signing_key, other_key):
    keys = FakeKeys(_jwks(("k1", signing_key)))
    client = _client(tmp_path, keys=keys)
    assert client.get("/api/health", headers={JWT_HEADER: _jwt(signing_key)}).status_code == 200
    keys.document = _jwks(("k1", signing_key), ("k2", other_key))
    for _ in range(3):
        assert client.get("/api/health", headers={JWT_HEADER: _jwt(other_key, kid="k2")}).status_code == 401
    assert keys.calls == 1


def test_the_refetch_happens_once_the_minute_is_up(signing_key, other_key, monkeypatch):
    from workbench import cloudflare_access

    now = [1000.0]
    monkeypatch.setattr(cloudflare_access.time, "monotonic", lambda: now[0])
    keys = FakeKeys(_jwks(("k1", signing_key)))
    access = CloudflareAccess(TEAM, AUD, fetch=keys)
    access.verify(_jwt(signing_key))
    keys.document = _jwks(("k1", signing_key), ("k2", other_key))
    now[0] += 61
    access.verify(_jwt(other_key, kid="k2"))
    assert keys.calls == 2
    with pytest.raises(cloudflare_access.AccessDenied):
        access.verify(_jwt(other_key, kid="k3"))
    assert keys.calls == 2  # one fetch a minute at most


def test_unreachable_keys_answer_503(tmp_path, signing_key):
    client = _client(tmp_path, keys=FakeKeys(None))
    response = client.get("/api/health", headers={JWT_HEADER: _jwt(signing_key)})
    assert response.status_code == 503
    assert response.json() == {"error": "Could not fetch Cloudflare Access keys"}


def test_the_pairing_cookie_is_not_accepted_on_the_public_address(cf):
    token = _token(cf)
    local = cf.get(f"/?t={token}", headers={"Host": "127.0.0.1:8766"})
    cookie = local.headers["Set-Cookie"].split(";")[0]
    cf.cookies.clear()
    assert cf.get("/api/health", headers={"Cookie": cookie}).status_code == 401


def test_the_token_is_refused_on_the_public_address(cf, signing_key):
    token = _token(cf)
    signed_in = {JWT_HEADER: _jwt(signing_key)}
    pairing = cf.get(f"/?t={token}", headers=signed_in)
    assert pairing.status_code == 403
    assert "Set-Cookie" not in pairing.headers
    assert cf.get(f"/?t={'0' * 32}", headers=signed_in).status_code == 403  # never checked, so no oracle
    bearer = cf.get("/api/health", headers={**signed_in, "Authorization": f"Bearer {token}"})
    assert bearer.status_code == 403
    assert cf.get("/api/health", headers={"Authorization": f"Bearer {token}"}).status_code == 403


def test_a_local_request_still_needs_the_token(cf, signing_key):
    local = {"Host": "127.0.0.1:8766"}
    assert cf.get("/api/health", headers={**local, JWT_HEADER: _jwt(signing_key)}).status_code == 401
    assert cf.get("/api/health", headers={**local, "Authorization": f"Bearer {_token(cf)}"}).status_code == 200


def test_the_host_and_origin_rules_still_hold(cf, signing_key):
    signed_in = {JWT_HEADER: _jwt(signing_key)}
    assert cf.get("/api/health", headers={**signed_in, "Host": "evil.example"}).status_code == 400
    for origin in (None, "https://evil.example", "http://wb.example.test"):
        headers = {**signed_in, **({"Origin": origin} if origin else {})}
        assert cf.post("/api/token/rotate", headers=headers).status_code == 403
    preflight = {**signed_in, "Origin": ORIGIN, "Access-Control-Request-Method": "POST"}
    assert cf.options("/api/health", headers=preflight).status_code == 403
    with (
        pytest.raises(WebSocketDenialResponse) as denied,
        cf.websocket_connect(f"ws://{HOST}/api/ws", headers={**signed_in, "Origin": "https://evil.example"}),
    ):
        pass
    assert denied.value.status_code == 403


def test_a_signed_in_page_gets_its_socket_and_hears_the_mode(cf, signing_key):
    headers = {JWT_HEADER: _jwt(signing_key), "Origin": ORIGIN}
    with cf, cf.websocket_connect(f"ws://{HOST}/api/ws", headers=headers) as socket:
        hello = socket.receive_json()
    assert hello["type"] == "hello"
    assert hello["access"] == {"auth": "cloudflare", "public": True}


def test_the_local_page_hears_it_is_not_public(cf):
    headers = {"Authorization": f"Bearer {_token(cf)}"}
    with cf, cf.websocket_connect("ws://127.0.0.1:8766/api/ws", headers=headers) as socket:
        assert socket.receive_json()["access"] == {"auth": "cloudflare", "public": False}


def test_pairing_is_local_only_and_links_to_the_local_address(cf, signing_key):
    signed_in = {JWT_HEADER: _jwt(signing_key)}
    assert cf.get("/api/pair", headers=signed_in).status_code == 403
    assert cf.get("/api/pair.svg", headers=signed_in).status_code == 403
    local = {"Host": "127.0.0.1:8766", "Authorization": f"Bearer {_token(cf)}"}
    pair = cf.get("/api/pair", headers=local).json()
    assert pair == {"url": f"http://127.0.0.1:8766/?t={_token(cf)}", "auth": "cloudflare"}


def test_rotating_from_the_public_page_does_not_close_its_socket(cf, signing_key):
    headers = {JWT_HEADER: _jwt(signing_key), "Origin": ORIGIN}
    with cf, cf.websocket_connect(f"ws://{HOST}/api/ws", headers=headers) as socket:
        socket.receive_json()
        assert cf.post("/api/token/rotate", headers=headers).status_code == 204
        time.sleep(1.5)  # the hub checks the token every second
        socket.send_json({"type": "resume", "seq": {}})
        assert socket.receive_json()["type"] in ("hello", "state")


# --- off ---


def test_off_admits_a_public_request_with_nothing(tmp_path):
    client = _client(tmp_path, auth="off")
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/token/rotate", headers={"Origin": ORIGIN}).status_code == 204


def test_off_keeps_the_host_origin_and_token_rules(tmp_path):
    client = _client(tmp_path, auth="off")
    token = _token(client)
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/api/token/rotate").status_code == 403
    assert client.post("/api/token/rotate", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get(f"/?t={token}").status_code == 403
    assert client.get("/api/health", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert client.get("/api/pair").status_code == 403
    local = {"Host": "127.0.0.1:8766"}
    assert client.get("/api/health", headers=local).status_code == 401
    assert client.get("/api/health", headers={**local, "Authorization": f"Bearer {token}"}).status_code == 200


# --- token ---


@pytest.mark.parametrize("days", [365, 30])
def test_the_pairing_cookie_lasts_cookie_days(tmp_path, days):
    client = _client(tmp_path, auth="token", cookie_days=days)
    token = _token(client)
    for host in (HOST, "127.0.0.1:8766"):
        cookie = client.get(f"/?t={token}", headers={"Host": host}).headers["Set-Cookie"]
        assert f"Max-Age={days * 86400}" in cookie
        client.cookies.clear()


def test_token_mode_is_unchanged_on_the_public_address(tmp_path):
    client = _client(tmp_path, auth="token")
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={"Authorization": f"Bearer {_token(client)}"}).status_code == 200


# --- config ---


def _load(tmp_path, values):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return load_config(path)


def test_config_defaults(tmp_path):
    cfg = _load(tmp_path, {})
    assert (cfg.auth, cfg.cloudflare, cfg.cookie_days) == ("token", {}, 365)


@pytest.mark.parametrize("team", ["bench", "Bench.cloudflareaccess.com", "https://bench.cloudflareaccess.com/"])
def test_the_team_is_normalised(tmp_path, team):
    cfg = _load(tmp_path, {"public_url": PUBLIC, "auth": "cloudflare", "cloudflare": {"team": team, "aud": AUD}})
    assert cfg.cloudflare == {"team": "bench", "aud": AUD}


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"public_url": PUBLIC, "auth": "google"}, "auth must be token, cloudflare or off"),
        ({"public_url": PUBLIC, "auth": "cloudflare"}, "auth cloudflare needs cloudflare.team"),
        ({"public_url": PUBLIC, "auth": "cloudflare", "cloudflare": {"team": TEAM}}, "needs cloudflare.team"),
        ({"public_url": PUBLIC, "auth": "cloudflare", "cloudflare": {"aud": AUD}}, "needs cloudflare.team"),
        ({"public_url": PUBLIC, "auth": "cloudflare", "cloudflare": {"team": "a b", "aud": AUD}}, "cloudflare.team"),
        ({"public_url": PUBLIC, "cloudflare": {"team": TEAM, "aud": AUD, "x": 1}}, "Unknown cloudflare key: x"),
        ({"auth": "off"}, "set public_url"),
        ({"cookie_days": 0}, "cookie_days must be"),
        ({"cookie_days": "365"}, "cookie_days must be"),
    ],
)
def test_bad_auth_config_is_refused(tmp_path, values, message):
    with pytest.raises(ConfigError, match=message):
        _load(tmp_path, values)


def test_serve_refuses_cloudflare_without_team_and_aud(tmp_path, capsys):
    (tmp_path / "config.json").write_text(json.dumps({"public_url": PUBLIC, "auth": "cloudflare"}), encoding="utf-8")
    args = ["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), "serve", "--port", "0"]
    assert main(args) == 2
    assert "cloudflare.team" in capsys.readouterr().err


@pytest.mark.parametrize(("auth", "said"), [("cloudflare", "Cloudflare Access"), ("off", "auth is off")])
def test_pair_prints_the_local_link_and_says_the_public_address_needs_none(tmp_path, capsys, auth, said):
    values = {"public_url": PUBLIC, "auth": auth}
    if auth == "cloudflare":
        values["cloudflare"] = {"team": TEAM, "aud": AUD}
    (tmp_path / "config.json").write_text(json.dumps(values), encoding="utf-8")
    assert main(["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), "pair", "--json"]) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["url"] == f"http://127.0.0.1:8766/?t={payload['token']}"
    assert payload["auth"] == auth
    assert "needs no pairing" in captured.err
    assert said in captured.err


def test_the_key_is_built_from_the_jwks_numbers(signing_key):
    """Guard on the test's own JWKS: the key the checker rebuilds is the one that signed."""
    access = CloudflareAccess(TEAM, AUD, fetch=FakeKeys(_jwks(("k1", signing_key))))
    rebuilt = access._key("k1").public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    original = signing_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert rebuilt == original
