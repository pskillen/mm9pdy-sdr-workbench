import asyncio
import time
from importlib.util import find_spec
from threading import Thread

import pytest
import uvloop
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from workbench.config import Config
from workbench.secret import rotate_token
from workbench.server.app import create_app
from workbench.server.ws import _QUEUE_LIMIT, _Client

_BASE = "http://127.0.0.1:49152"
_WS = _BASE.replace("http:", "ws:") + "/api/ws"


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(data_dir=tmp_path), demo=True)
    with TestClient(app, base_url=_BASE, backend_options={"use_uvloop": find_spec("uvloop") is not None}) as client:
        yield client


@pytest.fixture
def bearer(client):
    return {"Authorization": f"Bearer {client.app.state.wb.tokens.current()}"}


def test_first_hello_and_presence_updates(client, bearer):
    with client.websocket_connect(_WS, headers=bearer) as first:
        hello = first.receive_json()
        assert hello["type"] == "hello"
        assert {"version", "git_sha"} == set(hello["server"])
        assert hello["state"]["server"]["value"]["demo"] is True
        first_id = hello["client_id"]
        [device] = hello["state"]["presence"]["value"]["devices"]
        assert device == {
            "id": first_id,
            "label": "Browser",
            "since": device["since"],
            "last_seen": device["since"],
        }
        first.send_json({"type": "hi", "device": "Desktop"})
        with client.websocket_connect(_WS, headers=bearer) as second:
            second_hello = second.receive_json()
            assert second_hello["client_id"] != first_id
            second.send_json({"type": "hi", "device": "Phone"})
            while True:
                state = first.receive_json()["state"]
                devices = state["presence"]["value"]["devices"]
                if [device["label"] for device in devices] == ["Desktop", "Phone"]:
                    break
        while True:
            state = first.receive_json()["state"]
            if len(state["presence"]["value"]["devices"]) == 1:
                assert state["presence"]["value"]["devices"][0]["id"] == first_id
                break


def test_bad_resume_baseline_gets_fresh_hello(client, bearer):
    with client.websocket_connect(_WS, headers=bearer) as socket:
        hello = socket.receive_json()
        assert hello["type"] == "hello"
        socket.send_json({"type": "resume", "seq": {"state": 99}})
        while (message := socket.receive_json())["type"] != "hello":
            pass
        assert message["client_id"] == hello["client_id"]
        assert message["seq"].get("state", 0) < 99
        assert message["state"] == hello["state"]


def test_worker_updates_are_coalesced(client, bearer):
    hub = client.app.state.wb.hub

    def publish():
        for number in range(50):
            hub.publish_state("meter", {"number": number})
            time.sleep(0.001)
        hub.publish_state("other", {"enabled": True})
        # Place a marker after the coalescing timer has had time to fire.
        time.sleep(0.2)
        hub.publish("test_done", {})

    with client.websocket_connect(_WS, headers=bearer) as socket:
        assert socket.receive_json()["type"] == "hello"
        worker = Thread(target=publish)
        worker.start()
        updates = []
        while (message := socket.receive_json())["type"] != "test_done":
            assert message["type"] == "state"
            assert "server" not in message["state"]
            updates.append(message["state"])
        worker.join()
        meter = [update["meter"] for update in updates if "meter" in update]
        assert 1 <= len(meter) <= 2
        assert meter[-1] == {"rev": 50, "value": {"number": 49}}
        assert updates[-1]["other"] == {"rev": 1, "value": {"enabled": True}}


def test_overflow_drops_oldest_waterfall_and_resyncs_only_slow_client(tmp_path):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub
    slow, fast = _Client("token"), _Client("token")

    async def exercise():
        async with hub.running():
            hub._clients.update({slow, fast})
            hub.publish("notice", {"message": "keep this"})
            for number in range(_QUEUE_LIMIT - 1):
                hub.publish_binary(number.to_bytes(2))
                await asyncio.sleep(0)
                fast.pending.clear()

            hub.publish_binary(b"overflow")
            await asyncio.sleep(0)
            assert list(fast.pending) == [b"overflow"]
            assert len(slow.pending) == _QUEUE_LIMIT
            assert slow.pending[0]["message"] == "keep this"
            assert slow.pending[1] == b"\0\2"
            assert slow.pending[-2] == b"overflow"
            assert slow.pending[-1]["type"] == "hello"
            assert slow.pending[-1]["seq"]["wf"] == _QUEUE_LIMIT

            # With JSON-only backlog, coalesced state can still recover with hello.
            slow.pending.clear()
            for number in range(_QUEUE_LIMIT):
                hub.publish("notice", {"number": number})
            hub.publish("notice", {"message": "latest"})
            await asyncio.sleep(0)
            assert slow.pending[0]["message"] == "latest"
            assert slow.pending[1]["type"] == "hello"

    uvloop.run(exercise())


def test_rotating_token_closes_every_socket(client, bearer, tmp_path):
    token = client.app.state.wb.tokens.current()
    assert client.get("/", params={"t": token}).status_code == 200
    with (
        client.websocket_connect(_WS, headers={"Origin": _BASE}) as first,
        client.websocket_connect(_WS, headers=bearer) as second,
    ):
        first.receive_json()
        second.receive_json()
        rotate_token(tmp_path)
        for socket in (first, second):
            with pytest.raises(WebSocketDisconnect) as closed:
                while True:
                    socket.receive_json()
            assert closed.value.code == 4401


def test_socket_refuses_missing_token_and_cookie_without_origin(client):
    with pytest.raises(WebSocketDenialResponse) as denied, client.websocket_connect(_WS):
        pytest.fail("upgrade should have been denied")
    assert denied.value.status_code == 401

    token = client.app.state.wb.tokens.current()
    client.get("/", params={"t": token})
    with pytest.raises(WebSocketDenialResponse) as denied, client.websocket_connect(_WS):
        pytest.fail("upgrade should have been denied")
    assert denied.value.status_code == 403
