"""The Claude API reader (stub client only; never the network)."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import pytest

from workbench.reader import ReadError, ShotImage
from workbench.reader.anthropic import ROWS_SCHEMA, AnthropicReader
from workbench.screen_presets import resolve_preset

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20 + b"\xff\xd9"
KEY = "sk-test-key-not-real"
PRESET = resolve_preset("d890-list@1")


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


def image(**kwargs) -> ShotImage:
    return ShotImage(JPEG, (400, 300), (40.0, 30.0, 200.0, 160.0), PRESET, **kwargs)


def reader(client: StubClient) -> AnthropicReader:
    def factory(key, timeout_s):
        assert key == KEY
        return client

    return AnthropicReader("claude-sonnet-5-5", KEY, True, key_env="ANTHROPIC_API_KEY", client_factory=factory)


def ok_payload(rows):
    return FakeResponse("end_turn", [TextBlock("text", json.dumps({"rows": rows}))])


def test_the_request_carries_the_model_schema_image_and_hint():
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
    assert PRESET.hint.split(":")[0] in content[1]["text"]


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

    def factory(key, timeout_s):
        return Client()

    AnthropicReader("claude-sonnet-5-5", KEY, True, client_factory=factory).read(image(), 5)
    assert beta_calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
    assert beta_calls[0]["fallbacks"] == "default"


def test_haiku_does_not_send_fallback_beta():
    calls = []

    class Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return ok_payload([{"badge": 1, "text": "ok", "unsure": []}])

    class Client:
        messages = Messages()
        beta = None

    AnthropicReader("claude-haiku-5-5", KEY, True, client_factory=lambda key, timeout_s: Client()).read(image(), 5)
    assert "betas" not in calls[0]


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


def test_unsure_becomes_doubt_and_dashes_fold():
    client = StubClient([ok_payload([{"badge": 1, "text": "a\u2014b", "unsure": [2]}])])
    row = reader(client).read(image(), 5).rows[0]
    assert row.text == "a-b" and row.doubt == (2,)


def test_errors_never_expose_the_key(caplog):
    import anthropic

    class BetaMessages:
        def create(self, **kwargs):
            response = type(
                "Response",
                (),
                {
                    "request": type("Request", (), {})(),
                    "status_code": 401,
                    "headers": type("Headers", (), {"get": lambda self, k, default=None: default})(),
                },
            )()
            raise anthropic.AuthenticationError("bad key", response=response, body=None)

    class Broken:
        beta = type("Beta", (), {"messages": BetaMessages()})()

    with pytest.raises(ReadError, match="API key was refused"):
        AnthropicReader("claude-sonnet-5-5", KEY, True, client_factory=lambda key, timeout_s: Broken()).read(image(), 5)
    assert KEY not in caplog.text


def test_problem_when_the_key_is_missing():
    found = AnthropicReader("claude-sonnet-5-5", "", True)
    assert found.problem() == "ANTHROPIC_API_KEY is not set"


def test_problem_when_send_photos_is_off():
    found = AnthropicReader("claude-sonnet-5-5", KEY, False)
    assert found.problem() and "send_photos" in found.problem()
