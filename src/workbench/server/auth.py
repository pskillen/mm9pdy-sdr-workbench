import hmac
import re
from html import escape
from urllib.parse import quote, quote_from_bytes, urlencode

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from workbench.cloudflare_access import AccessDenied, CloudflareAccess, KeysUnavailable
from workbench.public_url import PublicUrl
from workbench.secret import SecretError, TokenSource, cookie_for
from workbench.server.runtime import authority_host

SECURITY_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'"
    ),
}
# The one policy a route may set for itself: a file that may load or run nothing (a plug-in's SVG).
STRICT_CSP = "default-src 'none'; style-src 'unsafe-inline'"
_SECURITY_NAMES = {name.lower().encode() for name in SECURITY_HEADERS}
_NOT_PAIRED = "Not paired: open the pairing link from `sdr-workbench pair`"
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_NOT_SIGNED_IN = "Not signed in through Cloudflare Access: reload the page to sign in"
_NO_KEYS = "Could not fetch Cloudflare Access keys"
_NO_TOKEN_HERE = {
    "cloudflare": "The public address signs in through Cloudflare Access: it takes no pairing link or token",
    "off": "The public address takes no pairing link or token",
}


def _matches(value: str | None, expected: str) -> bool:
    return value is not None and hmac.compare_digest(value.encode("utf-8"), expected.encode("ascii"))


class AuthMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        bind: str,
        tokens: TokenSource,
        public: PublicUrl | None = None,
        auth: str = "token",
        access: CloudflareAccess | None = None,
        cookie_days: int = 365,
    ):
        if auth not in ("token", "cloudflare", "off") or (auth == "cloudflare") != (access is not None):
            raise ValueError("auth cloudflare needs its Access checker, and only it")
        self.app = app
        self.public = public
        self.auth = auth
        self.access = access
        self.cookie_max_age = cookie_days * 86400
        hosts = "|".join(re.escape(host) for host in {authority_host(bind), "localhost", "127.0.0.1"})
        self.host_pattern = re.compile(rf"(?:{hosts})(?::[0-9]{{1,5}})?", re.ASCII | re.IGNORECASE)
        self.tokens = tokens

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] in ("http.response.start", "websocket.http.response.start", "websocket.accept"):
                own = [v for k, v in message.get("headers", []) if k.lower() == b"content-security-policy"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in _SECURITY_NAMES]
                security = SECURITY_HEADERS
                if own and own[0] == STRICT_CSP.encode():  # only this exact policy; any other is replaced by the app's
                    security = {**SECURITY_HEADERS, "Content-Security-Policy": STRICT_CSP}
                digest = scope.get("state", {}).get("import_map_hash")
                if message["type"] == "http.response.start" and message["status"] == 200 and digest:
                    policy = SECURITY_HEADERS["Content-Security-Policy"]
                    policy = policy.replace("script-src 'self';", f"script-src 'self' 'sha256-{digest}';")
                    security = {**SECURITY_HEADERS, "Content-Security-Policy": policy}
                headers.extend((key.lower().encode(), value.encode()) for key, value in security.items())
                message = {**message, "headers": headers}
            await send(message)

        response = await self._check(HTTPConnection(scope))
        if response is None:
            await self.app(scope, receive, send_with_headers)
        elif scope["type"] == "http":
            await response(scope, receive, send_with_headers)
        elif "websocket.http.response" in scope.get("extensions", {}):
            await send_with_headers(
                {
                    "type": "websocket.http.response.start",
                    "status": response.status_code,
                    "headers": response.raw_headers,
                }
            )
            await send({"type": "websocket.http.response.body", "body": response.body})
        else:
            await send({"type": "websocket.close", "code": 1008})

    async def _check(self, request: HTTPConnection) -> Response | None:
        hosts = request.headers.getlist("host")
        host = hosts[0] if len(hosts) == 1 else ""
        # A public request is one whose Host is the configured public address: the proxy keeps that name, serves it
        # over HTTPS and strips the base path, so the browser's address differs from the one seen here.
        public = self.public if self.public is not None and self.public.serves(host) else None
        if public is None and not self.host_pattern.fullmatch(host):
            return JSONResponse({"error": "Invalid Host"}, status_code=400)
        request.state.public = public is not None

        method = request.scope.get("method")
        if method == "OPTIONS" and "access-control-request-method" in request.headers:
            return JSONResponse({"error": "CORS preflights are not allowed"}, status_code=403)

        if public is not None and self.auth != "token":
            return await self._check_public(request, public)

        try:
            token = self.tokens.current()
        except (SecretError, OSError):
            return JSONResponse({"error": "Could not read the pairing secret. Check it with sdr-workbench token."}, 503)

        cookie = cookie_for(token)
        if method == "GET" and "t" in request.query_params:
            supplied = request.query_params.getlist("t")
            if len(supplied) != 1 or not _matches(supplied[0], token):
                return JSONResponse({"error": _NOT_PAIRED}, status_code=401)
            raw_path = request.scope.get("raw_path")
            path = quote_from_bytes(raw_path, safe="/%") if raw_path else quote(request.scope["path"], safe="/")
            query = urlencode([(key, value) for key, value in request.query_params.multi_items() if key != "t"])
            if public is None:
                site, base, secure = f"{request.scope['scheme']}://{host}", "/", request.scope["scheme"] == "https"
            else:
                site, base, secure = public.origin + public.base.rstrip("/"), public.base, True
            location = f"{site}{path}" + (f"?{query}" if query else "")
            destination = escape(location)
            response = HTMLResponse(
                '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Paired</title>'
                f'<link rel="icon" href="{base}favicon.ico">'
                f'<meta http-equiv="refresh" content="0;url={destination}"></head>'
                f'<body><a href="{destination}">Paired. Continue</a></body></html>',
                headers={"Cache-Control": "no-store"},
            )
            response.set_cookie(
                "wb",
                cookie,
                httponly=True,
                samesite="strict",
                path=base,
                secure=secure,
                max_age=self.cookie_max_age,
            )
            return response

        authorization = request.headers.getlist("authorization")
        if len(authorization) == 1:
            scheme, _, credential = authorization[0].partition(" ")
            if scheme.lower() == "bearer" and _matches(credential, token):
                request.state.workbench_token = token
                return None
        if not _matches(request.cookies.get("wb"), cookie):
            return JSONResponse({"error": _NOT_PAIRED}, status_code=401)

        if (refused := _origin_refused(request, host, public)) is not None:
            return refused
        request.state.workbench_token = token
        return None

    async def _check_public(self, request: HTTPConnection, public: PublicUrl) -> Response | None:
        """A public request when the gateway's sign-in, not the token, is the proof (auth cloudflare or off)."""
        # The token is for the local address and scripts: here it is refused, never checked. A pairing cookie left
        # from token mode is ignored, so an old phone keeps working.
        if (request.scope.get("method") == "GET" and "t" in request.query_params) or request.headers.getlist(
            "authorization"
        ):
            return JSONResponse({"error": _NO_TOKEN_HERE[self.auth]}, status_code=403)
        if self.access is not None:
            assertions = request.headers.getlist("cf-access-jwt-assertion")
            if len(assertions) != 1:
                return JSONResponse({"error": _NOT_SIGNED_IN}, status_code=401)
            try:
                await run_in_threadpool(self.access.verify, assertions[0])
            except AccessDenied:
                return JSONResponse({"error": _NOT_SIGNED_IN}, status_code=401)
            except KeysUnavailable:
                return JSONResponse({"error": _NO_KEYS}, status_code=503)
        if (refused := _origin_refused(request, "", public)) is not None:
            return refused
        request.state.workbench_token = None
        return None


def _origin_refused(request: HTTPConnection, host: str, public: PublicUrl | None) -> Response | None:
    """Cookie and gateway sign-ins are sent by the browser itself: a write or socket must come from this page."""
    if request.scope.get("method") in _WRITE_METHODS or request.scope["type"] == "websocket":
        origins = request.headers.getlist("origin")
        accepted = {f"http://{host.lower()}", f"https://{host.lower()}"} if public is None else {public.origin}
        if len(origins) != 1 or origins[0].lower() not in accepted:
            return JSONResponse({"error": "Origin must match Host"}, status_code=403)
    return None
