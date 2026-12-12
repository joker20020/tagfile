"""Outbound WAN connection adapter. Device mTLS runs inside the relay byte stream."""

import asyncio
from contextlib import contextmanager
from pathlib import Path
import socket
import ssl
from threading import Event, Thread
from urllib.parse import urlsplit

from .relay_wire import (
    HANDSHAKE_TIMEOUT, HEARTBEAT, LIMIT, PROTOCOL, RENDEZVOUS_TIMEOUT, close_writer, receive, send, tunnel,
)
from .transfer import validate_digest


RELAY_CREDENTIAL_SERVICE = "Tagfile WAN Relay"


def endpoint(url):
    if not isinstance(url, str) or not 0 < len(url) <= 512:
        raise ValueError("请输入有效的 TLS 中继地址")
    parsed = urlsplit(url.strip())
    if (parsed.scheme != "tls" or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("中继地址格式为 tls://主机:端口，地址中请勿填写密钥")
    port = 443 if parsed.port is None else parsed.port
    if not port:
        raise ValueError("中继端口应为 1 到 65535")
    return parsed.hostname, port


def credentials_backend():
    import os

    if os.name == "nt":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()
    import keyring
    return keyring.get_keyring()


class RelayClient:
    def __init__(self, identity, url, token, address, allow_inbound, ca_file=None):
        if not isinstance(token, str) or not 32 <= len(token.encode()) <= 512:
            raise ValueError("中继密钥至少需要 32 个字节")
        self._host, self._port = endpoint(url)
        self.url = url
        self._identity = identity
        self._token = token
        self._address = address
        self._allow_inbound = allow_inbound
        self._context = ssl.create_default_context(cafile=Path(ca_file) if ca_file else None)
        self._context.minimum_version = ssl.TLSVersion.TLSv1_3
        self.connected = False
        self.error = None
        self._ready = Event()
        self._tasks = set()
        self._thread = Thread(target=self._run, name="tagfile-relay", daemon=True)

    def start(self):
        self._thread.start()
        if not self._ready.wait(HANDSHAKE_TIMEOUT):
            raise OSError("无法启动中继连接")

    def _run(self):
        asyncio.run(self._run_async())

    async def _run_async(self):
        self._loop = asyncio.get_running_loop()
        self._registration = asyncio.current_task()
        self._ready.set()
        delay = 1
        try:
            while True:
                try:
                    await self._register()
                except ssl.SSLCertVerificationError:
                    self.error = "无法验证中继服务器证书，请核对地址和信任证书。"
                except PermissionError:
                    self.error = "中继拒绝连接，请核对中继密钥。"
                except (EOFError, OSError, TimeoutError, ValueError, TypeError, KeyError):
                    self.error = "中继连接中断，正在重试。"
                if self.connected:
                    delay = 1
                self.connected = False
                await asyncio.sleep(delay)
                delay = min(delay * 2, 15)
        except asyncio.CancelledError:
            pass
        finally:
            self.connected = False

    def stop(self):
        if not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._registration.cancel)
        self._thread.join(timeout=4)

    async def _open(self, action, **parameters):
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self._host, self._port, ssl=self._context, server_hostname=self._host,
                                    ssl_handshake_timeout=HANDSHAKE_TIMEOUT, limit=LIMIT),
            HANDSHAKE_TIMEOUT,
        )
        try:
            hello = await receive(reader)
            if hello.get("protocol") != PROTOCOL:
                raise ValueError("中继版本不兼容")
            challenge = validate_digest(hello["challenge"])
            request = {"protocol": PROTOCOL, "action": action, "deviceId": self._identity.device_id,
                       "certificate": self._identity.certificate, **parameters}
            await send(writer, {"token": self._token, "request": request,
                                "signature": self._identity.sign({"challenge": challenge, "request": request})})
        except BaseException:
            await close_writer(writer)
            raise
        return reader, writer

    @staticmethod
    async def _reply(reader, status, timeout=HANDSHAKE_TIMEOUT):
        response = await receive(reader, timeout)
        if response.get("error") == "authentication":
            raise PermissionError("中继身份验证失败")
        if response.get("error") == "offline":
            raise ConnectionError("对端当前未连接到中继")
        if response.get("status") != status:
            raise ValueError("中继连接响应无效")

    def _background(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _register(self):
        reader, writer = await self._open("register")
        try:
            await self._reply(reader, "registered")
            self.connected = True
            self.error = None
            while True:
                try:
                    invitation = await receive(reader, HEARTBEAT)
                except TimeoutError:
                    await send(writer, {"status": "ping"})
                    continue
                source = validate_digest(invitation["source"])
                ticket = validate_digest(invitation["ticket"])
                if len(self._tasks) < 16 and self._allow_inbound(source):
                    self._background(self._join(ticket))
                    await send(writer, {"status": "ping"})
                else:
                    await send(writer, {"decline": ticket})
        finally:
            await close_writer(writer)

    async def _join(self, ticket):
        try:
            reader, writer = await self._open("join", ticket=ticket)
            try:
                await self._reply(reader, "ready")
                local_reader, local_writer = await asyncio.wait_for(
                    asyncio.open_connection(*self._address), HANDSHAKE_TIMEOUT,
                )
                try:
                    await tunnel(reader, writer, local_reader, local_writer)
                finally:
                    await close_writer(local_writer)
            finally:
                await close_writer(writer)
        except (EOFError, OSError, TimeoutError, ValueError, TypeError, KeyError):
            pass

    async def _dial(self, peer, bridge):
        try:
            reader, writer = await self._open("dial", target=peer)
            try:
                await self._reply(reader, "ready", RENDEZVOUS_TIMEOUT + HANDSHAKE_TIMEOUT)
                local_reader, local_writer = await asyncio.open_connection(sock=bridge)
            except BaseException:
                await close_writer(writer)
                raise
        except BaseException:
            bridge.close()
            raise

        async def forward():
            try:
                await tunnel(reader, writer, local_reader, local_writer)
            finally:
                await close_writer(local_writer)
                await close_writer(writer)

        self._background(forward())

    @contextmanager
    def dial(self, peer, timeout):
        local, bridge = socket.socketpair()
        submitted = False
        try:
            if self._loop.is_closed():
                raise ConnectionError("中继连接已关闭")
            operation = asyncio.run_coroutine_threadsafe(self._dial(peer, bridge), self._loop)
            submitted = True
            try:
                operation.result(timeout=RENDEZVOUS_TIMEOUT + 3 * HANDSHAKE_TIMEOUT)
            except BaseException:
                operation.cancel()
                raise
            local.settimeout(timeout)
            yield local
        finally:
            local.close()
            if not submitted:
                bridge.close()
