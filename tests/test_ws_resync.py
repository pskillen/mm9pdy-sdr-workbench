import asyncio
from base64 import b64decode
from unittest.mock import AsyncMock, Mock

import uvloop

from workbench.config import Config
from workbench.live import pack_wf
from workbench.server.app import create_app
from workbench.server.ws import _QUEUE_LIMIT, _Client


def _row(number: int) -> bytes:
    return pack_wf(number, number / 50, 0, 0, bytes(140))


def _seq(row: bytes) -> int:
    return int.from_bytes(row[1:5], "little")


def _hub(tmp_path):
    return create_app(Config(data_dir=tmp_path)).state.wb.hub


def test_stalled_client_resync_moves_to_the_tail_when_later_rows_drop(tmp_path):
    hub = _hub(tmp_path)
    slow = _Client("token")

    async def exercise():
        async with hub.running():
            hub._clients.add(slow)
            for number in range(1, 500):
                hub.publish_binary(_row(number))
                await asyncio.sleep(0)

            [hello] = [frame for frame in slow.pending if isinstance(frame, dict)]
            queue = list(slow.pending)
            assert slow.pending_hello is hello
            assert len(queue) <= _QUEUE_LIMIT
            behind = [frame for frame in queue[queue.index(hello) :] if isinstance(frame, bytes)]
            # The snapshot reaches the row just before the first one queued behind it: no gap.
            assert _seq(b64decode(hello["wf"][-1])) >= _seq(behind[0]) - 1 if behind else True
            assert _seq(b64decode(hello["wf"][-1])) > 400

    uvloop.run(exercise())


def test_rows_dropped_while_a_hello_is_in_flight_get_one_follow_up(tmp_path):
    hub = _hub(tmp_path)
    slow = _Client("token")
    sent = []
    gate = None

    async def send_json(frame):
        sent.append(frame)
        if len(sent) == 1:
            await gate.wait()

    socket = Mock(send_json=send_json, send_bytes=AsyncMock())

    async def exercise():
        nonlocal gate
        gate = asyncio.Event()
        async with hub.running():
            hub._clients.add(slow)
            for number in range(1, _QUEUE_LIMIT + 2):
                hub.publish_binary(_row(number))
                await asyncio.sleep(0)
            sender = asyncio.create_task(slow.send_frames(socket))
            try:
                await asyncio.sleep(0)
                assert sent[0]["type"] == "hello" and slow.pending_hello is sent[0]
                for number in range(_QUEUE_LIMIT + 2, 3 * _QUEUE_LIMIT):
                    hub.publish_binary(_row(number))
                    await asyncio.sleep(0)
                assert slow.resync_after_send
                gate.set()
                await asyncio.sleep(0.05)
                hellos = [frame for frame in sent if frame["type"] == "hello"]
                assert len(hellos) == 2
                assert not slow.resync_after_send
                assert b64decode(hellos[1]["wf"][-1]) == _row(3 * _QUEUE_LIMIT - 1)
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)

    uvloop.run(exercise())


def test_onset_row_reaches_a_thinned_client_before_its_event(tmp_path):
    hub = _hub(tmp_path)
    phone = _Client("token", wf_every=2)

    async def exercise():
        async with hub.running():
            hub._clients.add(phone)
            for number in range(1, 4):
                hub.publish_binary(_row(number))
            await asyncio.sleep(0)
            assert list(phone.pending) == [_row(1), _row(3)]
            phone.pending.clear()
            hub.publish_binary(_row(4))
            hub.publish("onair", {"on": True, "t": 0.08})
            await asyncio.sleep(0)
            assert phone.pending[0] == _row(4)
            assert phone.pending[1]["type"] == "onair"
            assert len(phone.pending) == 2

    uvloop.run(exercise())
