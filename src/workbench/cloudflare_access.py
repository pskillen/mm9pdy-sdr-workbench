"""Checks the `Cf-Access-Jwt-Assertion` header Cloudflare Access adds to every request that passed its sign-in.

The token is an RS256 JWT signed by one of the team's keys, published at
`https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`. Keys are cached and fetched again for a key id the cache
does not know, at most once a minute. Nothing here logs who signed in or the token itself.
"""

import base64
import binascii
import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

log = logging.getLogger("workbench.auth")

LEEWAY_S = 30  # clock skew allowed on exp and nbf
REFETCH_S = 60  # at most one key fetch a minute once keys are held
RETRY_S = 10  # while no key was ever fetched
_MAX_KEYS_BYTES = 1 << 20
_WARNED_LIMIT = 16

KeyFetcher = Callable[[], dict]  # returns the JWKS document; raises OSError or ValueError when it cannot


class AccessDenied(Exception):
    """The request did not prove it passed Cloudflare Access."""


class KeysUnavailable(Exception):
    """The team's signing keys could not be fetched."""


def certs_url(team: str) -> str:
    return f"https://{team}.cloudflareaccess.com/cdn-cgi/access/certs"


def fetch_url(url: str, timeout: float = 5.0) -> KeyFetcher:
    def fetch() -> dict:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(_MAX_KEYS_BYTES))

    return fetch


def _b64(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError):
        raise AccessDenied("malformed token") from None


def _int(value: object) -> int:
    if not isinstance(value, str):
        raise TypeError("key number is not a string")
    return int.from_bytes(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)), "big")


def _rsa_keys(document: object) -> dict[str, rsa.RSAPublicKey]:
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise TypeError("not a key set")
    keys = {}
    for jwk in document["keys"]:
        if not isinstance(jwk, dict) or jwk.get("kty") != "RSA" or not isinstance(jwk.get("kid"), str):
            continue
        try:
            keys[jwk["kid"]] = rsa.RSAPublicNumbers(_int(jwk.get("e")), _int(jwk.get("n"))).public_key()
        except (ValueError, TypeError, binascii.Error):
            continue
    return keys


class CloudflareAccess:
    def __init__(self, team: str, aud: str, *, fetch: KeyFetcher | None = None, clock: Callable[[], float] = time.time):
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.aud = aud
        self._fetch = fetch if fetch is not None else fetch_url(certs_url(team))
        self._clock = clock
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._fetched_at: float | None = None  # monotonic time of the last attempt
        self._lock = threading.Lock()
        self._warned: set[str] = set()

    def _key(self, kid: str) -> rsa.RSAPublicKey:
        with self._lock:
            key = self._keys.get(kid)
            if key is not None:
                return key
            now = time.monotonic()
            wait = REFETCH_S if self._keys else RETRY_S
            if self._fetched_at is None or now - self._fetched_at >= wait:
                self._fetched_at = now
                try:
                    keys = _rsa_keys(self._fetch())
                except (OSError, ValueError, TypeError) as exc:
                    log.warning("Could not fetch the Cloudflare Access keys: %s", exc.__class__.__name__)
                    if not self._keys:
                        raise KeysUnavailable from None
                else:
                    if keys:
                        self._keys = keys
                    elif not self._keys:
                        raise KeysUnavailable
            elif not self._keys:
                raise KeysUnavailable
            key = self._keys.get(kid)
            if key is None:
                raise AccessDenied("unknown key")
            return key

    def verify(self, assertion: str) -> dict:
        """The token's claims; AccessDenied for anything that does not verify, KeysUnavailable without keys."""
        parts = assertion.split(".")
        if len(parts) != 3:
            raise AccessDenied("malformed token")
        try:
            header = json.loads(_b64(parts[0]))
        except ValueError:
            raise AccessDenied("malformed token") from None
        if not isinstance(header, dict) or header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise AccessDenied("not an RS256 token")
        key = self._key(header["kid"])
        try:
            key.verify(_b64(parts[2]), f"{parts[0]}.{parts[1]}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        except (InvalidSignature, UnicodeEncodeError):
            raise AccessDenied("bad signature") from None
        try:
            claims = json.loads(_b64(parts[1]))
        except ValueError:
            raise AccessDenied("malformed token") from None
        if not isinstance(claims, dict) or claims.get("iss") != self.issuer:
            raise AccessDenied("wrong issuer")
        audience = claims.get("aud")
        audiences = [audience] if isinstance(audience, str) else audience if isinstance(audience, list) else []
        if self.aud not in audiences:
            self._warn_audience(audiences)
            raise AccessDenied("wrong audience")
        now = self._clock()
        exp, nbf = claims.get("exp"), claims.get("nbf")
        if type(exp) not in (int, float) or exp + LEEWAY_S < now:
            raise AccessDenied("expired")
        if nbf is not None and (type(nbf) not in (int, float) or nbf - LEEWAY_S > now):
            raise AccessDenied("not yet valid")
        return claims

    def _warn_audience(self, audiences: list) -> None:
        seen = ", ".join(str(a)[:128] for a in audiences[:4]) or "none"
        if seen in self._warned or len(self._warned) >= _WARNED_LIMIT:
            return
        self._warned.add(seen)
        log.warning(
            "A Cloudflare Access token for this team carries audience %s, not the configured cloudflare.aud. "
            "If that is this workbench's Access application, set cloudflare.aud to it.",
            seen,
        )
