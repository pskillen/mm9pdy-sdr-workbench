"""A tiny HTTPS reverse proxy that strips a base path, as nginx does in front of a `public_url` workbench.

It serves one request per connection (websockets stay open), keeps the browser's Host, and answers 404 to anything
outside the base path, noting it, so a page that asks for a root-absolute URL is caught.
"""

import asyncio
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PrefixProxy:
    base: str
    port: int = 0
    upstream: int = 0  # the workbench's port, set once it is listening
    forwarded: list[str] = field(default_factory=list)  # "METHOD /stripped/path", upgrades marked "WS"
    outside: list[str] = field(default_factory=list)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            request, *headers = head[:-4].decode("latin-1").split("\r\n")
            method, target, protocol = request.split(" ")
            if not target.startswith(self.base):
                self.outside.append(f"{method} {target.split('?')[0]}")
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            target = target[len(self.base) - 1 :]
            upgrade = any(line.lower().startswith("upgrade:") for line in headers)
            if not upgrade:
                headers = [line for line in headers if not line.lower().startswith("connection:")]
                headers.append("Connection: close")
            headers.append("X-Forwarded-Proto: https")
            self.forwarded.append(f"{'WS' if upgrade else method} {target.split('?')[0]}")
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.upstream)
            up_writer.write("\r\n".join([f"{method} {target} {protocol}", *headers, "", ""]).encode("latin-1"))
            sending = asyncio.create_task(_pump(reader, up_writer))
            try:
                await _pump(up_reader, writer)
            finally:
                sending.cancel()
                up_writer.close()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


@contextmanager
def prefix_proxy(base: str, cert: Path, key: Path) -> Iterator[PrefixProxy]:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(cert, key)
    proxy = PrefixProxy(base)
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        start = asyncio.start_server(proxy.handle, "127.0.0.1", 0, ssl=context)
        server = asyncio.run_coroutine_threadsafe(start, loop).result(5)
        proxy.port = server.sockets[0].getsockname()[1]
        yield proxy
        loop.call_soon_threadsafe(server.close)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
