"""Standalone authenticated TLS rendezvous and opaque relay for Tagfile devices."""

import asyncio
from dataclasses import dataclass
from hmac import compare_digest
import os
from pathlib import Path
import secrets
import signal
import ssl

from cryptography.exceptions import InvalidSignature

from .identity import fingerprint, public_key, verify
from .relay_wire import (
    HANDSHAKE_TIMEOUT, HEARTBEAT, LIMIT, PROTOCOL, RENDEZVOUS_TIMEOUT, close_writer, receive, send, tunnel,
)


@dataclass
class Pending:
    target: str
    accepted: asyncio.Future
    done: asyncio.Event


class RelayServer:
    def __init__(self, token, certfile, keyfile, *, host="0.0.0.0", port=7443, limit=256):
        if not isinstance(token, str) or not 32 <= len(token.encode()) <= 512:
            raise ValueError("中继密钥至少需要 32 个字节")
        if type(limit) is not int or not 8 <= limit <= 1024:
            raise ValueError("连接数量应为 8 到 1024")
        self._token = token.encode()
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._context.minimum_version = ssl.TLSVersion.TLSv1_3
        self._context.load_cert_chain(certfile, keyfile)
        self._address = (host, port)
        self._limit = limit
        self._registrations = {}
        self._pending = {}
        self._tasks = set()
        self._server = None

    async def start(self):
        self._server = await asyncio.start_server(
            self._handle, *self._address, ssl=self._context, ssl_handshake_timeout=HANDSHAKE_TIMEOUT, limit=LIMIT,
        )
        return self._server.sockets[0].getsockname()

    async def close(self):
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _authenticate(self, reader, writer):
        challenge = secrets.token_hex(32)
        await send(writer, {"protocol": PROTOCOL, "challenge": challenge})
        message = await receive(reader)
        token = message.get("token")
        if not isinstance(token, str) or not compare_digest(token.encode(), self._token):
            raise PermissionError("authentication")
        request = message["request"]
        certificate = request["certificate"]
        device_id = fingerprint(public_key(certificate))
        if request.get("protocol") != PROTOCOL or request.get("deviceId") != device_id:
            raise PermissionError("authentication")
        try:
            verify(certificate, {"challenge": challenge, "request": request}, message["signature"])
        except InvalidSignature as error:
            raise PermissionError("authentication") from error
        return device_id, request

    async def _handle(self, reader, writer):
        if len(self._tasks) >= self._limit:
            await close_writer(writer)
            return
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            device, request = await self._authenticate(reader, writer)
            action = request["action"]
            if action == "register":
                await self._register(device, reader, writer)
            elif action == "dial":
                await self._dial(device, request["target"], reader, writer)
            elif action == "join":
                await self._join(device, request["ticket"], reader, writer)
            else:
                raise ValueError("request")
        except PermissionError:
            try:
                await send(writer, {"error": "authentication"})
            except (EOFError, OSError, TimeoutError):
                pass
        except (EOFError, OSError, TimeoutError, AttributeError, KeyError, TypeError, ValueError, RecursionError):
            pass
        finally:
            self._tasks.discard(task)
            await close_writer(writer)

    async def _register(self, device, reader, writer):
        current = self._registrations.get(device)
        self._registrations[device] = writer
        if current is not None:
            current.close()
        try:
            await send(writer, {"status": "registered"})
            while True:
                message = await receive(reader, 3 * HEARTBEAT)
                if message == {"status": "ping"}:
                    continue
                if "decline" not in message:
                    return
                pending = self._pending.get(message["decline"])
                if pending is not None and pending.target == device and not pending.accepted.done():
                    pending.accepted.set_exception(ConnectionError("registration declined"))
        finally:
            if self._registrations.get(device) is writer:
                del self._registrations[device]

    async def _dial(self, device, target, reader, writer):
        registered = self._registrations.get(target)
        if registered is None or registered.is_closing() or target == device:
            await send(writer, {"error": "offline"})
            return
        ticket = secrets.token_hex(32)
        pending = Pending(target, asyncio.get_running_loop().create_future(), asyncio.Event())
        self._pending[ticket] = pending
        try:
            try:
                await send(registered, {"ticket": ticket, "source": device})
                peer_reader, peer_writer = await asyncio.wait_for(pending.accepted, RENDEZVOUS_TIMEOUT)
            except (OSError, TimeoutError):
                await send(writer, {"error": "offline"})
                return
            await send(peer_writer, {"status": "ready"})
            await send(writer, {"status": "ready"})
            await tunnel(reader, writer, peer_reader, peer_writer)
        finally:
            del self._pending[ticket]
            pending.done.set()

    async def _join(self, device, ticket, reader, writer):
        pending = self._pending.get(ticket)
        if pending is None or pending.target != device or pending.accepted.done():
            await send(writer, {"error": "invalid-ticket"})
            return
        pending.accepted.set_result((reader, writer))
        await pending.done.wait()


async def _main():
    secret_path = os.environ.get("TAGFILE_RELAY_TOKEN_FILE")
    if secret_path:
        token = Path(secret_path).read_text(encoding="utf-8").strip()
    else:
        token = os.environ.get("TAGFILE_RELAY_TOKEN", "").strip()
    relay = RelayServer(
        token,
        os.environ.get("TAGFILE_RELAY_CERT", "/tls/fullchain.pem"),
        os.environ.get("TAGFILE_RELAY_KEY", "/tls/privkey.pem"),
        host=os.environ.get("TAGFILE_RELAY_HOST", "0.0.0.0"),
        port=int(os.environ.get("TAGFILE_RELAY_PORT", "7443")),
        limit=int(os.environ.get("TAGFILE_RELAY_LIMIT", "256")),
    )
    address = await relay.start()
    print(f"Tagfile WAN relay listening on {address[0]}:{address[1]}", flush=True)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stopping.set)
        except NotImplementedError:
            pass
    try:
        await stopping.wait()
    finally:
        await relay.close()


if __name__ == "__main__":
    asyncio.run(_main())
