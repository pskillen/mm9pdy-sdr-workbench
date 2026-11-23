"""Markdown from projects and analysers, rendered to an HTML fragment that is safe to insert in the page.

Project Markdown is written by agents, so it is never trusted: raw HTML is off (a `<script>` shows as text), only
`http`, `https` and `mailto` links and `#anchor` links survive (a relative path keeps its text but is not a link) (`javascript:`, `data:` and
every other scheme are dropped, leaving the link text), images are replaced by their alt text, and links open in a new
tab without a referrer.
"""

from __future__ import annotations

from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml
from markdown_it.token import Token
from markdown_it.utils import OptionsDict

ALLOWED_SCHEMES = ("http:", "https:", "mailto:")
MAX_CHARS = 300_000


def _scheme_ok(url: str) -> bool:
    cleaned = "".join(ch for ch in url if ch.isprintable() and not ch.isspace()).lower()
    head = cleaned.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if ":" not in head:
        return True  # relative path, anchor or query: no scheme
    return cleaned.startswith(ALLOWED_SCHEMES)


def _build() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "breaks": False}).enable("table")
    md.validateLink = _scheme_ok  # type: ignore[method-assign]

    renderer = md.renderer

    def link_open(_self, tokens: list[Token], idx: int, options: OptionsDict, env: dict) -> str:
        token = tokens[idx]
        href = token.attrGet("href")
        if href is None or not str(href).lower().startswith((*ALLOWED_SCHEMES, "#")):
            token.attrs.pop("href", None)  # a relative path means nothing from here: the text stays, inert
        else:
            token.attrSet("target", "_blank")
            token.attrSet("rel", "noopener noreferrer nofollow")
        return renderer.renderToken(tokens, idx, options, env)

    def image(_self, tokens: list[Token], idx: int, options: OptionsDict, env: dict) -> str:
        alt = renderer.renderInlineAsText(tokens[idx].children, options, env) or "image"
        return f"<em>[{escapeHtml(alt)}]</em>"

    md.add_render_rule("link_open", link_open)
    md.add_render_rule("image", image)
    return md


_MD = _build()


def render(text: str) -> str:
    """The HTML fragment for `text`. Text over the size cap is cut first. Never raises on odd input."""
    if not text:
        return ""
    return _MD.render(text[:MAX_CHARS])
