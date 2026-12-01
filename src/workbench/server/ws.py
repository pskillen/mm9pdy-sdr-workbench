import asyncio
import json
from base64 import b64encode
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from threading import Lock
from uuid import uuid4

from anyio import create_task_group
from starlette.websockets import WebSocket, WebSocketDisconnect

from workbench.secret import SecretError, TokenSource
from workbench.server.state import StateStore

_QUEUE_LIMIT = 200
_WF_HISTORY = 400
_WF_HELLO = 40
_STATE_INTERVAL = 0.1
_TOKEN_INTERVAL = 1
_PRESENCE_INTERVAL = 5

Frame = dict | bytes


@dataclass(eq=False)
class _Client:
    token: str | None  # None: signed in by the gateway on the public address, not by the token
    public: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    label: str = "Browser"
    since: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    last_seen: str = field(init=False)
    wf_every: int = 1
    wf_last: int = 0
    pending: deque[Frame] = field(default_factory=deque)
    pending_hello: dict | None = None
    deferred_hello: dict | None = None
    make_hello: Callable[[], dict] | None = None
    resync_after_send: bool = False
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
                if self.deferred_hello is not None:
                    self.pending.append(self.deferred_hello)
                    self.deferred_hello = None
                if isinstance(frame, bytes):
                    await ws.send_bytes(frame)
                else:
                    await ws.send_json(frame)
                    if frame is self.pending_hello:
                        self.pending_hello = None
                        if self.resync_after_send:
                            self._queue_follow_up_hello()
            self.ready.clear()

    def _queue_follow_up_hello(self) -> None:
        # Rows dropped while the last hello was on the wire left a gap after it.
        self.resync_after_send = False
        if self.make_hello is None:
            return
        self.pending_hello = hello = self.make_hello()
        if len(self.pending) < _QUEUE_LIMIT:
            self.pending.append(hello)
        else:
            self.deferred_hello = hello


class Hub:
    def __init__(self, tokens: TokenSource, server: dict, *, demo: bool, auth: str = "token"):
        self._tokens = tokens
        self._auth = auth
        self._server = server
        self._state = StateStore(server={**server, "demo": demo}, presence={"devices": []})
        self._clients: set[_Client] = set()
        self._seq: dict[str, int] = {}
        self._wf_rows: deque[bytes] = deque(maxlen=_WF_HISTORY)
        self._wf_count = 0
        self._live_run: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._flush: asyncio.TimerHandle | None = None
        self._publish_lock = Lock()
        self._pending: dict[object, Callable[[], None]] = {}
        self._pending_binary: deque[object] = deque()

    @asynccontextmanager
    async def running(self):
        with self._publish_lock:
            self._loop = asyncio.get_running_loop()
        maintenance = asyncio.create_task(self._maintain())
        try:
            yield
        finally:
            with self._publish_lock:
                self._loop = None
                self._pending.clear()
                self._pending_binary.clear()
            if self._flush is not None:
                self._flush.cancel()
                self._flush = None
            maintenance.cancel()
            await asyncio.gather(maintenance, return_exceptions=True)

    def publish(self, kind: str, payload: dict) -> None:
        """Queue a JSON event from any thread."""
        self._schedule(partial(self._broadcast_json, kind, deepcopy(payload)))

    def publish_state(self, part: str, value: dict) -> None:
        """Replace a named state part from any thread."""
        self._schedule(partial(self._set_state, part, deepcopy(value)), part=part)

    def reset_waterfall(self, run: str | None = None) -> None:
        """Start a fresh run history in publication order."""
        self._schedule(partial(self._reset_waterfall, run))

    def publish_binary(self, data: bytes) -> None:
        """Queue an encoded waterfall frame from any thread."""
        self._schedule(partial(self._broadcast_binary, bytes(data)), binary=True)

    def _schedule(self, callback: Callable[[], None], *, part: str | None = None, binary: bool = False) -> None:
        with self._publish_lock:
            loop = self._loop
            if loop is None:
                raise RuntimeError("The WebSocket hub is not running")
            needs_drain = not self._pending
            key = object() if part is None else part
            if part is not None:
                # Keep the latest state update in its publication order.
                self._pending.pop(part, None)
            if binary:
                if len(self._pending_binary) == _QUEUE_LIMIT:
                    del self._pending[self._pending_binary.popleft()]
                self._pending_binary.append(key)
            self._pending[key] = callback
            if needs_drain:
                loop.call_soon_threadsafe(self._drain_publications)

    def _drain_publications(self) -> None:
        with self._publish_lock:
            pending, self._pending = self._pending, {}
            self._pending_binary.clear()
        for callback in pending.values():
            callback()

    def _advance(self, kind: str) -> int:
        seq = self._seq.get(kind, 0) + 1
        self._seq[kind] = seq
        return seq

    def _hello(self, client: _Client) -> dict:
        rows = list(self._wf_rows)[-_WF_HELLO:]
        # Row n of the run is live for this client when (n - 1) % wf_every == 0.
        first = self._wf_count - len(rows) + 1
        rows = [row for n, row in enumerate(rows, first) if (n - 1) % client.wf_every == 0]
        return {
            "type": "hello",
            "server": self._server,
            "seq": self._seq.copy(),
            "state": self._state.snapshot(),
            "client_id": client.id,
            # How this page's address signs in: the page offers pairing only where the token is the proof.
            "access": {"auth": self._auth, "public": client.public},
            "live_run": self._live_run,
            "wf": [b64encode(row).decode("ascii") for row in rows],
        }

    def _drop_oldest_binary(self, client: _Client) -> bool:
        queue = client.pending
        hello = client.pending_hello
        # A hello that is no longer queued is on the wire or deferred, so every queued row follows it.
        after_hello = hello is not None and not any(frame is hello for frame in queue)
        for index, frame in enumerate(queue):
            if frame is hello:
                after_hello = True
            elif isinstance(frame, bytes):
                del queue[index]
                if after_hello:
                    self._refresh_hello(client)
                return True
        return False

    def _refresh_hello(self, client: _Client) -> None:
        """Rows queued behind the pending hello were dropped, so it no longer joins them. Move it to the tail."""
        hello = client.pending_hello
        queue = client.pending
        if hello is client.deferred_hello:
            client.pending_hello = client.deferred_hello = self._hello(client)
        elif any(frame is hello for frame in queue):
            kept = [frame for frame in queue if frame is not hello]
            queue.clear()
            queue.extend(kept)
            client.pending_hello = fresh = self._hello(client)
            queue.append(fresh)
        else:
            # Already on the wire: send one follow-up when it completes.
            client.resync_after_send = True

    def _offer(self, client: _Client, frame: Frame) -> None:
        if client.revoked.is_set():
            return
        if client.make_hello is None:
            client.make_hello = partial(self._hello, client)
        binary = isinstance(frame, bytes)
        hello = frame if isinstance(frame, dict) and frame["type"] == "hello" else None
        if hello is not None and client.pending_hello is not None:
            return

        queue = client.pending
        overflow = len(queue) == _QUEUE_LIMIT
        keep_frame = True
        if overflow:
            if self._drop_oldest_binary(client):
                if hello is None and client.pending_hello is None:
                    self._drop_oldest_binary(client)
            elif binary:
                keep_frame = False
            else:
                # A JSON-only backlog can fall back to a fresh state snapshot.
                queue.clear()
                client.pending_hello = None
                client.deferred_hello = None
                keep_frame = frame["type"] != "state"

        if keep_frame:
            queue.append(frame)
        if hello is not None:
            client.pending_hello = hello
        elif overflow and client.pending_hello is None:
            client.pending_hello = self._hello(client)
            if len(queue) < _QUEUE_LIMIT:
                queue.append(client.pending_hello)
            else:
                # Send the snapshot when the sender frees the next slot.
                client.deferred_hello = client.pending_hello
        client.ready.set()

    def _broadcast_json(self, kind: str, payload: dict) -> None:
        frame = {**payload, "type": kind, "seq": self._advance(kind)}
        for client in self._clients:
            if kind == "onair" and self._wf_rows and client.wf_last != self._wf_count:
                # The transition row must reach a thinned client before its event.
                client.wf_last = self._wf_count
                self._offer(client, self._wf_rows[-1])
            self._offer(client, frame)

    def _reset_waterfall(self, run: str | None) -> None:
        self._wf_rows.clear()
        self._wf_count = 0
        self._live_run = run
        for client in self._clients:
            client.wf_last = 0
        self._set_state("onair", {"on": False, "t": 0.0})
        self._broadcast_json("wf_reset", {"run": run})

    def _broadcast_binary(self, data: bytes) -> None:
        self._advance("wf")
        self._wf_rows.append(data)
        self._wf_count += 1
        for client in self._clients:
            if (self._wf_count - 1) % client.wf_every == 0:
                client.wf_last = self._wf_count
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
                if client.token is not None and client.token != token:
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
            elif data.get("type") == "wf_every":
                n = data.get("n")
                if type(n) is int and n in (1, 2, 3):
                    client.wf_every = n
            elif data.get("type") == "resume" and isinstance(data.get("seq"), dict):
                # A fresh baseline also handles a server restart.
                self._offer(client, self._hello(client))

    async def serve(self, ws: WebSocket) -> None:
        client = _Client(ws.state.workbench_token, public=ws.state.public)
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
