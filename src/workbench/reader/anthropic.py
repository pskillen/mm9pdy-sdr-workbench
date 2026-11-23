"""Read one screen shot through the Claude Messages API (opt-in; never called from tests without a stub client)."""

from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from workbench.reader import ReadError, Reading, Row, ShotImage

ROWS_SCHEMA = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "badge": {"type": ["integer", "null"]},
                    "text": {"type": "string"},
                    "unsure": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["badge", "text", "unsure"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["rows"],
    "additionalProperties": False,
}

_FONT_TRAPS = (
    "Write a plain hyphen (-), never an em dash or en dash. "
    "Write Latin n, never Cyrillic п. "
    "A row starting with the status glyph is *, never X (for example *0 is not X0)."
)

_ROW_RULES = (
    "Copy the characters exactly as shown; do not interpret, correct or complete them. "
    "A character you cannot read is ?. "
    "unsure lists the 0-based positions in text you are not sure of. "
    "Give one entry per visible row, top to bottom, with its row number badge when the row has one. "
    "A row may be cut off at the right edge: copy what is visible."
)

_FALLBACK_MODELS = frozenset({"claude-sonnet-5-5", "claude-opus-5-5"})
_LOG = logging.getLogger(__name__)


def _fold_text(text: str) -> str:
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    return text.replace("\u043f", "n")


def _instructions(preset) -> str:
    hint = (preset.hint or "").strip()
    parts = [part for part in (hint, _FONT_TRAPS, _ROW_RULES) if part]
    return "\n".join(parts)


def _needs_fallback(model: str) -> bool:
    return model in _FALLBACK_MODELS


def default_client_factory(api_key: str, timeout_s: float):
    import anthropic

    return anthropic.Anthropic(api_key=api_key, timeout=timeout_s, max_retries=1)


class AnthropicReader:
    """One Messages request per shot: the whole frame as JPEG, structured rows in the answer."""

    def __init__(
        self,
        model: str,
        key: str,
        send_photos: bool,
        *,
        key_env: str = "ANTHROPIC_API_KEY",
        client_factory: Callable[[str, float], Any] | None = None,
    ):
        self.model = model
        self.key = key
        self.send_photos = bool(send_photos)
        self.key_env = key_env
        self.name = f"anthropic:{model}"
        self.label = f"Claude API ({model})"
        self._client_factory = client_factory or default_client_factory

    def problem(self) -> str | None:
        try:
            import anthropic  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            return "The Claude reader needs the reader extra: pip install 'sdr-workbench[reader]'"
        if not self.key:
            return f"{self.key_env} is not set"
        if not self.send_photos:
            return (
                "The Claude reader sends photos to the Claude API: "
                "set screen_reader.anthropic.send_photos to true to allow it"
            )
        return None

    def read(self, shot: ShotImage, timeout_s: float) -> Reading:
        problem = self.problem()
        if problem is not None:
            raise ReadError(problem)

        import anthropic

        began = time.monotonic()
        client = self._client_factory(self.key, timeout_s)
        b64 = base64.standard_b64encode(shot.jpeg).decode("ascii")
        instructions = _instructions(shot.preset)
        user_content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
            {"type": "text", "text": instructions},
        ]
        output_config = {"effort": "low", "format": {"type": "json_schema", "schema": ROWS_SCHEMA}}
        try:
            if _needs_fallback(self.model):
                response = client.beta.messages.create(
                    model=self.model,
                    max_tokens=2000,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    output_config=output_config,
                    messages=[{"role": "user", "content": user_content}],
                )
            else:
                response = client.messages.create(
                    model=self.model,
                    max_tokens=2000,
                    output_config=output_config,
                    messages=[{"role": "user", "content": user_content}],
                )
        except anthropic.AuthenticationError:
            reason = "The API key was refused"
            _LOG.warning("%s", reason)
            raise ReadError(reason) from None
        except anthropic.RateLimitError:
            reason = "The Claude API is busy. Read again in a minute."
            _LOG.warning("%s", reason)
            raise ReadError(reason) from None
        except (anthropic.APIConnectionError, anthropic.APITimeoutError):
            reason = "Could not reach the Claude API"
            _LOG.warning("%s", reason)
            raise ReadError(reason) from None
        except anthropic.APIStatusError as error:
            reason = f"The Claude API could not read this (error {error.status_code})"
            _LOG.warning("%s", reason)
            raise ReadError(reason) from None

        if response.stop_reason == "refusal":
            raise ReadError("The Claude API declined to read this screen. Type the rows.")
        if response.stop_reason == "max_tokens":
            raise ReadError("The reading was cut short. Read again.")

        text_block = next((block.text for block in response.content if getattr(block, "type", None) == "text"), None)
        if text_block is None:
            raise ReadError("The Claude API returned no text")

        try:
            payload = json.loads(text_block)
        except json.JSONDecodeError:
            raise ReadError("The Claude API returned unreadable text")

        rows = _parse_rows(payload, shot.preset)
        return Reading(rows, self.name, round(time.monotonic() - began, 3))


def _parse_rows(payload: dict, preset) -> list[Row]:
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise ReadError("The Claude API returned unreadable text")

    limit = (preset.rows.count + 2) if preset.rows is not None else 22
    raw = payload["rows"]
    if len(raw) > limit:
        raise ReadError("The Claude API returned too many rows")

    rows: list[Row] = []
    max_chars = preset.rows.max_chars if preset.rows is not None else 64
    for item in raw:
        if not isinstance(item, dict):
            raise ReadError("The Claude API returned unreadable text")
        badge = item.get("badge")
        if badge is not None and type(badge) is not int:
            raise ReadError("The Claude API returned unreadable text")
        text = item.get("text")
        if type(text) is not str:
            raise ReadError("The Claude API returned unreadable text")
        text = _fold_text(text)
        cut = len(text) > max_chars
        if cut:
            text = text[:max_chars]
        unsure = item.get("unsure")
        if not isinstance(unsure, list) or any(type(pos) is not int for pos in unsure):
            raise ReadError("The Claude API returned unreadable text")
        doubt = tuple(sorted({pos for pos in unsure if 0 <= pos < len(text)}))
        rows.append(Row(badge, text, doubt, cut))
    return rows
