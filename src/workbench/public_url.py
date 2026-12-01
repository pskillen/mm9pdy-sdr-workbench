"""The optional public address a reverse proxy serves the workbench at (config `public_url`).

The proxy strips the base path before it forwards, so nothing here changes routing: this is only what the browser
sees, for the Host and Origin checks, the pairing link and the cookie.
"""

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_NAME = re.compile(rf"(?:{_LABEL}\.)+{_LABEL}", re.ASCII)
_BASE = re.compile(r"/(?:[A-Za-z0-9_~-][A-Za-z0-9._~-]*/)*", re.ASCII)
_RULE = "public_url must be an https:// address with a host name and an optional path, e.g. https://host.example/sdr/"


@dataclass(frozen=True)
class PublicUrl:
    authority: str  # as a browser writes it: lower case, no default port
    base: str  # "/" or "/sdr/"

    @property
    def origin(self) -> str:
        return f"https://{self.authority}"

    @property
    def url(self) -> str:
        return f"{self.origin}{self.base}"

    def serves(self, host: str) -> bool:
        """Whether a request's Host header names this public address (the default port may be spelled out)."""
        host = host.lower()
        return host == self.authority or (":" not in self.authority and host == f"{self.authority}:443")


def parse_public_url(text: str) -> PublicUrl:
    """Raise ValueError with a plain message for anything but `https://name[:port][/path/]`."""
    if not isinstance(text, str) or not text.isascii() or any(c <= " " or c in "?#@\\" for c in text):
        raise ValueError(_RULE)
    parts = urlsplit(text)
    try:
        port = parts.port
    except ValueError:
        raise ValueError(_RULE) from None
    name = parts.hostname or ""
    if parts.scheme != "https" or not _NAME.fullmatch(name) or name.endswith(".localhost") or port == 0:
        raise ValueError(_RULE)
    try:
        ipaddress.ip_address(name)
    except ValueError:
        pass
    else:
        raise ValueError(_RULE)
    base = parts.path if parts.path.endswith("/") else f"{parts.path}/"
    if not _BASE.fullmatch(base):
        raise ValueError(_RULE)
    return PublicUrl(name if port in (None, 443) else f"{name}:{port}", base)


_TEAM_RULE = "cloudflare.team must be your team name, or its host <team>.cloudflareaccess.com"


def parse_cloudflare_team(text: str) -> str:
    """The bare team name from `team`, `team.cloudflareaccess.com` or `https://team.cloudflareaccess.com/`."""
    if not isinstance(text, str) or not text.isascii():
        raise ValueError(_TEAM_RULE)
    team = text.strip().lower().removeprefix("https://").rstrip("/").removesuffix(".cloudflareaccess.com")
    if not re.fullmatch(_LABEL, team, re.ASCII):
        raise ValueError(_TEAM_RULE)
    return team
