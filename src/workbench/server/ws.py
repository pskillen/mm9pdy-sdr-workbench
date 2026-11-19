import asyncio
import json
from collections import deque
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from anyio import create_task_group
from starlette.websockets import WebSocket, WebSocketDisconnect

from workbench.secret import SecretError, TokenSource
from workbench.server.state import StateStore

_QUEUE_LIMIT = 200
_STATE_INTERVAL = 0.1
_TOKEN_INTERVAL = 1
_PRESENCE_INTERVAL = 5

Frame = dict | bytes


@dataclass(eq=False)
class _Client:
    token: str
    id: str = field(default_factory=lambda: uuid4().hex)
    label: str = "Browser"
    since: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    last_seen: str = field(init=False)
    pending: deque[Frame] = field(default_factory=deque)
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    revoked: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.last_seen = self.since

    def presence(self) -> dict:
        return {"id": self.id, "label": self.label, "since": self.since, "last_seen": self.last_seen}

    async def send_frames(self, ws: WebSocket) -> None:
        while True:
            await self.ready.wait()
            while self.pending and not self.revoked.is_set():
                frame = self.pending.popleft()
                if isinstance(frame, bytes):
                    await ws.send_bytes(frame)
                else:
                    await ws.send_json(frame)
            self.ready.clear()


class Hub:
    def __init__(self, tokens: TokenSource, server: dict, *, demo: bool):
        self._tokens = tokens
        self._server = server
        self._state = StateStore(server={**server, "demo": demo}, presence={"devices": []})
        self._clients: set[_Client] = set()
        self._seq: dict[str, int] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._flush: asyncio.TimerHandle | None = None

    @asynccontextmanager
    async def running(self):
        self._loop = asyncio.get_running_loop()
        maintenance = asyncio.create_task(self._maintain())
        try:
            yield
        finally:
            self._loop = None
            if self._flush is not None:
                self._flush.cancel()
                self._flush = None
            maintenance.cancel()
            await asyncio.gather(maintenance, return_exceptions=True)

    def publish(self, kind: str, payload: dict) -> None:
        """Queue a JSON event from any thread."""
        self._schedule(self._broadcast_json, kind, deepcopy(payload))

    def publish_state(self, part: str, value: dict) -> None:
        """Replace a named state part from any thread."""
        self._schedule(self._set_state, part, deepcopy(value))

    def publish_binary(self, data: bytes) -> None:
        """Queue an encoded waterfall frame from any thread."""
        self._schedule(self._broadcast_binary, bytes(data))

    def _schedule(self, callback, *args) -> None:
        loop = self._loop
        if loop is None:
            raise RuntimeError("The WebSocket hub is not running")
        loop.call_soon_threadsafe(callback, *args)

    def _advance(self, kind: str) -> int:
        seq = self._seq.get(kind, 0) + 1
        self._seq[kind] = seq
        return seq

    def _hello(self, client: _Client) -> dict:
        return {
            "type": "hello",
            "server": self._server,
            "seq": self._seq.copy(),
            "state": self._state.snapshot(),
            "client_id": client.id,
        }

    @staticmethod
    def _drop_oldest_binary(queue: deque[Frame]) -> bool:
        for frame in queue:
            if isinstance(frame, bytes):
                queue.remove(frame)
                return True
        return False

    def _offer(self, client: _Client, frame: Frame) -> None:
        if client.revoked.is_set():
            return
        queue = client.pending
        if len(queue) < _QUEUE_LIMIT:
            queue.append(frame)
        else:
            if not self._drop_oldest_binary(queue):
                queue.clear()
            # Append the snapshot after surviving frames. Keep the new event
            # too if it adds information beyond the snapshot and room permits.
            if isinstance(frame, bytes):
                if len(queue) < _QUEUE_LIMIT - 1 or self._drop_oldest_binary(queue):
                    queue.append(frame)
            elif frame["type"] not in ("state", "hello"):
                if len(queue) == _QUEUE_LIMIT - 1 and not self._drop_oldest_binary(queue):
                    queue.popleft()
                queue.append(frame)
            queue.append(self._hello(client))
        client.ready.set()

    def _broadcast_json(self, kind: str, payload: dict) -> None:
        frame = {**payload, "type": kind, "seq": self._advance(kind)}
        for client in self._clients:
            self._offer(client, frame)

    def _broadcast_binary(self, data: bytes) -> None:
        self._advance("wf")
        for client in self._clients:
            self._offer(client, data)

    def _set_state(self, part: str, value: dict) -> None:
        if self._state.set(part, value) and self._flush is None:
            self._flush = asyncio.get_running_loop().call_later(_STATE_INTERVAL, self._flush_state)

    def _flush_state(self) -> None:
        self._flush = None
        self._broadcast_json("state", {"state": self._state.take_changes()})

    def _presence(self) -> None:
        devices = sorted((client.presence() for client in self._clients), key=lambda device: device["since"])
        self._set_state("presence", {"devices": devices})

    async def _maintain(self) -> None:
        loop = asyncio.get_running_loop()
        next_presence = loop.time() + _PRESENCE_INTERVAL
        while True:
            await asyncio.sleep(_TOKEN_INTERVAL)
            if not self._clients:
                continue
            try:
                token = self._tokens.current()
            except (SecretError, OSError):
                token = None
            for client in self._clients:
                if client.token != token:
                    client.revoked.set()
            if loop.time() >= next_presence:
                now = datetime.now(UTC).isoformat()
                for client in self._clients:
                    client.last_seen = now
                self._presence()
                next_presence = loop.time() + _PRESENCE_INTERVAL

    async def _receive(self, client: _Client, ws: WebSocket) -> None:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            text = message.get("text")
            if not text or len(text) > 2048:
                continue
            try:
                data = json.loads(text)
            except (ValueError, RecursionError):
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") == "hi" and data.get("device") in ("Desktop", "Phone"):
                client.label = data["device"]
                client.last_seen = datetime.now(UTC).isoformat()
                self._presence()
            elif data.get("type") == "resume" and isinstance(data.get("seq"), dict):
                # No replay history in this phase. A fresh baseline also
                # handles a server restart where sequence counters reset.
                self._offer(client, self._hello(client))

    async def serve(self, ws: WebSocket) -> None:
        client = _Client(ws.state.workbench_token)
        await ws.accept()
        self._clients.add(client)
        self._presence()
        self._offer(client, self._hello(client))
        try:
            async with create_task_group() as tasks:

                async def end_on_completion(action, *args) -> None:
                    try:
                        await action(*args)
                    except (WebSocketDisconnect, OSError):
                        pass
                    finally:
                        tasks.cancel_scope.cancel()

                tasks.start_soon(end_on_completion, client.send_frames, ws)
                tasks.start_soon(end_on_completion, self._receive, client, ws)
                tasks.start_soon(end_on_completion, client.revoked.wait)
        finally:
            self._clients.remove(client)
            self._presence()
        if client.revoked.is_set():
            try:
                async with asyncio.timeout(_TOKEN_INTERVAL):
                    await ws.close(code=4401)
            except (WebSocketDisconnect, OSError, TimeoutError):
                pass
