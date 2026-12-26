import asyncio
import time
from importlib.util import find_spec
from threading import Event, Thread
from unittest.mock import AsyncMock, Mock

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
        assert {"version", "git_sha", "runs_dir", "decoders"} == set(hello["server"])
        assert hello["server"]["decoders"] == {
            mode: {"label": label, "set": False, "program": None}
            for mode, label in (("dmr", "DMR"), ("p25", "P25"), ("nxdn", "NXDN"), ("dpmr", "dPMR"))
        }
        assert hello["state"]["server"]["value"]["demo"] is True
        # Where the runs live follows --data, so the page can write a run's folder for an agent.
        assert hello["state"]["server"]["value"]["runs_dir"] == str(client.app.state.wb.recording.store.root)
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
        # Apply every update on the hub's loop before the coalesce timer is due. A thread that sleeps between
        # publish_state calls loses revisions when the loop is busy (two updates collapse into one set) and can
        # also outrun the 100 ms window, so the client sees more than the coalesced pair.
        applied = Event()

        def burst():
            for number in range(50):
                hub._set_state("meter", {"number": number})
            hub._set_state("other", {"enabled": True})
            applied.set()

        hub._loop.call_soon_threadsafe(burst)
        assert applied.wait(2)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if hub._flush is None and not hub._state._dirty:
                break
            time.sleep(0.01)
        else:
            raise AssertionError("the coalesced state was not sent")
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


def test_a_worker_threads_state_updates_reach_the_client_and_the_latest_wins(client, bearer):
    # The test above applies its burst on the hub's loop so the revision count is exact. This one keeps the path a
    # worker really uses: publish_state from another thread. Updates still queued when the loop drains are replaced
    # by newer ones, so the revision count depends on load; the latest value and the order of parts do not.
    hub = client.app.state.wb.hub

    def publish():
        for number in range(50):
            hub.publish_state("meter", {"number": number})
        hub.publish_state("other", {"enabled": True})
        deadline = time.monotonic() + 2
        while hub._pending or hub._flush is not None or hub._state._dirty:
            if time.monotonic() > deadline:
                raise AssertionError("the published state was not sent")
            time.sleep(0.01)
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
        assert meter, "no meter update reached the client"
        assert meter[-1]["value"] == {"number": 49}
        assert 1 <= meter[-1]["rev"] <= 50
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


def test_binary_burst_preserves_queued_notice(tmp_path):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub
    slow = _Client("token")

    async def exercise():
        async with hub.running():
            hub._clients.add(slow)
            hub.publish("notice", {"message": "keep this"})
            for number in range(3 * _QUEUE_LIMIT):
                hub.publish_binary(number.to_bytes(2))
                await asyncio.sleep(0)

            assert slow.pending[0] == {"type": "notice", "seq": 1, "message": "keep this"}
            assert slow.pending[-1] == (3 * _QUEUE_LIMIT - 1).to_bytes(2)
            assert len(slow.pending) == _QUEUE_LIMIT

    uvloop.run(exercise())


def test_sustained_overflow_queues_one_hello(tmp_path):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub
    slow = _Client("token")

    async def exercise():
        async with hub.running():
            hub._clients.add(slow)
            for number in range(3 * _QUEUE_LIMIT):
                hub.publish_binary(number.to_bytes(2))
                await asyncio.sleep(0)
                if number >= _QUEUE_LIMIT:
                    hellos = [frame for frame in slow.pending if isinstance(frame, dict) and frame["type"] == "hello"]
                    assert len(hellos) == 1

    uvloop.run(exercise())


def test_json_only_queue_sends_all_notices_before_overflow_hello(tmp_path):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub
    slow = _Client("token")
    socket = Mock(send_json=AsyncMock(), send_bytes=AsyncMock())

    async def exercise():
        async with hub.running():
            hub._clients.add(slow)
            for number in range(_QUEUE_LIMIT):
                hub.publish("notice", {"number": number})
            hub.publish_binary(b"overflow")
            await asyncio.sleep(0)
            assert len(slow.pending) == _QUEUE_LIMIT

            sender = asyncio.create_task(slow.send_frames(socket))
            try:
                await asyncio.sleep(0)
                *notices, hello = [call.args[0] for call in socket.send_json.await_args_list]
                assert [notice["number"] for notice in notices] == list(range(_QUEUE_LIMIT))
                assert hello["type"] == "hello"
                assert slow.pending_hello is None
                socket.send_bytes.assert_not_awaited()
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)

    uvloop.run(exercise())


def test_worker_binary_burst_schedules_one_drain_and_delivers_latest_frames(tmp_path, monkeypatch):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub
    receiver = _Client("token")

    def publish():
        for number in range(10_000):
            hub.publish_binary(number.to_bytes(2))

    async def exercise():
        async with hub.running():
            hub._clients.add(receiver)
            loop = asyncio.get_running_loop()
            schedule = Mock(wraps=loop.call_soon_threadsafe)
            monkeypatch.setattr(loop, "call_soon_threadsafe", schedule)
            worker = Thread(target=publish)
            worker.start()
            # Hold the loop until the burst is buffered to exercise the backlog limit.
            worker.join()
            assert schedule.call_count == 1
            await asyncio.sleep(0)

            assert list(receiver.pending) == [number.to_bytes(2) for number in range(10_000 - _QUEUE_LIMIT, 10_000)]

    uvloop.run(exercise())


def test_pending_state_updates_coalesce_by_part(tmp_path):
    hub = create_app(Config(data_dir=tmp_path)).state.wb.hub

    def publish():
        hub.publish_state("meter", {"number": 1})
        hub.publish_state("other", {"enabled": True})
        hub.publish_state("meter", {"number": 2})

    async def exercise():
        async with hub.running():
            worker = Thread(target=publish)
            worker.start()
            worker.join()
            await asyncio.sleep(0)
            state = hub._state.snapshot()
            assert state["meter"] == {"rev": 1, "value": {"number": 2}}
            assert state["other"] == {"rev": 1, "value": {"enabled": True}}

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
