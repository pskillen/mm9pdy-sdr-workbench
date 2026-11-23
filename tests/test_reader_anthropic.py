"""The Claude API reader (stub client only; never the network)."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import pytest

from workbench.reader import ReadError, ShotImage, build_reader
from workbench.reader.anthropic import ROWS_SCHEMA, AnthropicReader, _fold_text
from workbench.screen_presets import resolve_preset

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20 + b"\xff\xd9"
KEY = "sk-test-key-not-real"
PRESET = resolve_preset("d890-list@1")

_PROMPT_SNIPPETS = (
    "AnyTone D890 menu list",
    "Write a plain hyphen (-), never an em dash or en dash.",
    "Write Latin n, never Cyrillic п.",
    "A row starting with the status glyph is *, never X",
    "A character you cannot read is ?.",
    "unsure lists the 0-based positions",
    "one entry per visible row",
    "cut off at the right edge",
)


@dataclass
class TextBlock:
    type: str
    text: str


@dataclass
class FakeResponse:
    stop_reason: str
    content: list


class StubMessages:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("no stub response")
        return self._responses.pop(0)


class StubBeta:
    def __init__(self, messages: StubMessages):
        self.messages = messages


class StubClient:
    def __init__(self, responses):
        self.beta = StubBeta(StubMessages(responses))
        self.last_timeout: float | None = None


def image(**kwargs) -> ShotImage:
    return ShotImage(JPEG, (400, 300), (40.0, 30.0, 200.0, 160.0), PRESET, **kwargs)


def reader(client: StubClient) -> AnthropicReader:
    def factory(key, timeout_s):
        assert key == KEY
        client.last_timeout = timeout_s
        return client

    return AnthropicReader("claude-sonnet-5-5", KEY, True, key_env="ANTHROPIC_API_KEY", client_factory=factory)


def ok_payload(rows):
    return FakeResponse("end_turn", [TextBlock("text", json.dumps({"rows": rows}))])


def test_the_request_carries_the_model_schema_image_and_prompt_traps():
    client = StubClient([ok_payload([{"badge": 1, "text": "P2 S0", "unsure": [3]}])])
    reading = reader(client).read(image(), 12.0)
    assert reading.rows[0].text == "P2 S0" and reading.rows[0].doubt == (3,)
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["output_config"]["effort"] == "low"
    assert call["output_config"]["format"]["schema"] == ROWS_SCHEMA
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/jpeg"
    assert base64.standard_b64decode(content[0]["source"]["data"]) == JPEG
    prompt = content[1]["text"]
    for snippet in _PROMPT_SNIPPETS:
        assert snippet in prompt, snippet


def test_sonnet_sends_the_fallback_beta(monkeypatch):
    beta_calls = []

    class BetaMessages:
        def create(self, **kwargs):
            beta_calls.append(kwargs)
            return ok_payload([{"badge": 1, "text": "ok", "unsure": []}])

    class Beta:
        messages = BetaMessages()

    class Client:
        beta = Beta()
        last_timeout = None

    AnthropicReader("claude-sonnet-5-5", KEY, True, client_factory=lambda key, timeout_s: Client()).read(image(), 5)
    assert beta_calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
    assert beta_calls[0]["fallbacks"] == "default"


def test_opus_sends_the_fallback_beta():
    beta_calls = []

    class BetaMessages:
        def create(self, **kwargs):
            beta_calls.append(kwargs)
            return ok_payload([{"badge": 1, "text": "ok", "unsure": []}])

    class Beta:
        messages = BetaMessages()

    class Client:
        beta = Beta()

    AnthropicReader("claude-opus-5-5", KEY, True, client_factory=lambda key, timeout_s: Client()).read(image(), 5)
    assert beta_calls[0]["betas"] == ["server-side-fallback-2026-07-01"]


def test_the_client_factory_receives_the_read_timeout():
    client = StubClient([ok_payload([{"badge": 1, "text": "ok", "unsure": []}])])
    reader(client).read(image(), 12.5)
    assert client.last_timeout == 12.5


@pytest.mark.parametrize(
    ("stop", "message"),
    [
        ("refusal", "The Claude API declined to read this screen"),
        ("max_tokens", "The reading was cut short"),
    ],
)
def test_stop_reasons_map_to_plain_words(stop, message):
    client = StubClient([FakeResponse(stop, [TextBlock("text", '{"rows":[]}')])])
    with pytest.raises(ReadError, match=message):
        reader(client).read(image(), 5)


def test_bad_json_too_many_rows_and_errors_map_to_plain_words():
    client = StubClient([FakeResponse("end_turn", [TextBlock("text", "not json")])])
    with pytest.raises(ReadError, match="unreadable"):
        reader(client).read(image(), 5)

    many = [{"badge": i, "text": "x", "unsure": []} for i in range(1, 20)]
    client = StubClient([ok_payload(many)])
    with pytest.raises(ReadError, match="too many rows"):
        reader(client).read(image(), 5)


def test_unsure_becomes_doubt_and_special_characters_fold():
    client = StubClient([ok_payload([{"badge": 1, "text": "a\u2014b\u2013d\u043fe", "unsure": [2]}])])
    row = reader(client).read(image(), 5).rows[0]
    assert row.text == "a-b-dne" and row.doubt == (2,)
    assert _fold_text("\u2014") == "-" and _fold_text("\u2013") == "-" and _fold_text("\u043f") == "n"


def test_a_row_longer_than_max_chars_is_kept_and_cut():
    long = "x" * (PRESET.rows.max_chars + 4)
    client = StubClient([ok_payload([{"badge": 1, "text": long, "unsure": []}])])
    row = reader(client).read(image(), 5).rows[0]
    assert len(row.text) == PRESET.rows.max_chars and row.cut is True


def _sdk_response(status: int):
    headers = type("Headers", (), {"get": lambda self, k, default=None: default})()
    return type("Response", (), {"request": type("Request", (), {})(), "status_code": status, "headers": headers})()


@pytest.mark.parametrize(
    ("exc", "message"),
    [
        ("AuthenticationError", "API key was refused"),
        ("RateLimitError", "busy"),
        ("APIConnectionError", "Could not reach"),
        ("APITimeoutError", "Could not reach"),
        ("APIStatusError", "error 500"),
    ],
)
def test_http_errors_map_to_plain_words(exc, message, caplog):
    import anthropic

    class BetaMessages:
        def create(self, **kwargs):
            if exc == "AuthenticationError":
                raise anthropic.AuthenticationError("bad", response=_sdk_response(401), body=None)
            if exc == "RateLimitError":
                raise anthropic.RateLimitError("busy", response=_sdk_response(429), body=None)
            if exc == "APIConnectionError":
                raise anthropic.APIConnectionError(request=object())
            if exc == "APITimeoutError":
                raise anthropic.APITimeoutError(request=object())
            raise anthropic.APIStatusError("fail", response=_sdk_response(500), body=None)

    class Broken:
        beta = type("Beta", (), {"messages": BetaMessages()})()

    with pytest.raises(ReadError, match=message) as caught:
        AnthropicReader("claude-sonnet-5-5", KEY, True, client_factory=lambda key, timeout_s: Broken()).read(image(), 5)
    assert KEY not in str(caught.value)
    assert KEY not in caplog.text
    assert caught.value.__cause__ is None


def test_problem_when_the_key_is_missing():
    found = AnthropicReader("claude-sonnet-5-5", "", True)
    assert found.problem() == "ANTHROPIC_API_KEY is not set"


def test_problem_when_send_photos_is_off():
    found = AnthropicReader("claude-sonnet-5-5", KEY, False)
    assert found.problem() and "send_photos" in found.problem()


def test_build_reader_returns_anthropic_with_the_env_key():
    from workbench.reader.anthropic import AnthropicReader

    found = build_reader(
        {"engine": "anthropic", "anthropic": {"send_photos": True, "key_env": "MY_KEY"}},
        {"MY_KEY": "secret"},
        demo=False,
    )
    assert isinstance(found, AnthropicReader)
    assert found.key == "secret"
    assert found.problem() is None


def test_build_reader_says_when_the_named_key_is_missing():
    found = build_reader(
        {"engine": "anthropic", "anthropic": {"send_photos": True, "key_env": "MY_KEY"}},
        {},
        demo=False,
    )
    assert found.problem() == "MY_KEY is not set"
