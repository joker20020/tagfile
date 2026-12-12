import asyncio
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from ipaddress import IPv4Address
import ssl
from threading import Thread
from time import monotonic, sleep

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from tagfile.sync.relay_server import RelayServer
from tagfile.sync.relay_wire import PROTOCOL, receive, send
from tagfile.sync.service import SyncService
from tagfile.workspace.registry import WorkspaceRegistry


def test_outbound_only_clients_sync_through_authenticated_relay(tmp_path):
    token = "test-key-a7c28d64271d4626886c650d0b137f5b"
    cert, key = tls_certificate(tmp_path)
    relay = RelayServer(token, cert, key, host="127.0.0.1", port=0)
    loop = asyncio.new_event_loop()
    started = Future()

    def run_relay():
        async def serve():
            address = await relay.start()
            started.set_result(address)
        try:
            loop.run_until_complete(serve())
            loop.run_forever()
        except BaseException as error:
            if not started.done():
                started.set_exception(error)
        finally:
            loop.run_until_complete(relay.close())
            loop.close()

    server = Thread(target=run_relay, daemon=True)
    server.start()
    registries = [WorkspaceRegistry(tmp_path / f"device-{i}") for i in range(3)]
    vault = MemoryVault()
    clients = [SyncService(tmp_path / f"device-{i}", registry.store, relay_credentials=vault)
               for i, registry in enumerate(registries)]
    a, b, denied = clients
    workspace, target, secret_space = [tmp_path / name for name in ("shared", "target", "private")]
    for folder in (workspace, target, secret_space):
        folder.mkdir()
    shared_id = registries[0].open(workspace).id
    private_id = registries[0].open(secret_space).id
    (workspace / "report.txt").write_bytes(b"transferred through the encrypted inner stream")
    payload = b"a" * (1024 * 1024) + b"b" * (1024 * 1024) + b"encrypted tail"
    (workspace / "multiple-blocks.bin").write_bytes(payload)
    a_id, b_id = a.identity(), b.identity()
    try:
        address = started.result(timeout=5)
        url = f"tls://127.0.0.1:{address[1]}"
        a.configure_relay(url, token, ca_file=cert)
        b.configure_relay(url, token, ca_file=cert)
        denied.configure_relay(url, "bad-token-should-not-be-accepted", ca_file=cert)
        until(lambda: a.relay_status()["connected"] and b.relay_status()["connected"])
        until(lambda: denied.relay_status()["error"] is not None)
        assert not denied.relay_status()["connected"]
        asyncio.run(assert_registration_cannot_use_another_devices_id(address, cert, token, a.device, b.device))
        assert a._server is None and b._server is None
        b.pair(a_id["certificate"], a_id["deviceId"], relay=True)
        with pytest.raises((OSError, ValueError)):
            b.spaces(a_id["deviceId"])
        a.pair(b_id["certificate"], b_id["deviceId"], relay=True)
        a.share(shared_id, b_id["deviceId"])
        assert b.spaces(a_id["deviceId"]) == [shared_id]
        a.listen()
        a.stop(relay=False)
        assert a.relay_status()["connected"]
        assert b.spaces(a_id["deviceId"]) == [shared_id]
        with pytest.raises(PermissionError):
            b.accept(private_id, a_id["deviceId"], target)
        b.accept(shared_id, a_id["deviceId"], target)
        registries[1].open(target)
        b.sync(shared_id, a_id["deviceId"])
        assert (target / "report.txt").read_bytes() == (workspace / "report.txt").read_bytes()
        assert sha256((target / "multiple-blocks.bin").read_bytes()).digest() == sha256(payload).digest()
        (target / "revised.txt").write_bytes(b"two-way WAN")
        b.sync(shared_id, a_id["deviceId"])
        assert (workspace / "revised.txt").read_bytes() == b"two-way WAN"
        assert token not in (tmp_path / "device-1" / "sync" / "relay.json").read_text()
        b.stop()
        b = SyncService(tmp_path / "device-1", registries[1].store, relay_credentials=vault)
        clients.append(b)
        until(lambda: b.relay_status()["connected"])
        assert b.spaces(a_id["deviceId"]) == [shared_id]
        b.disable_relay()
        assert not b.relay_status()["configured"]
        with pytest.raises((OSError, ValueError)):
            b.spaces(a_id["deviceId"])
    finally:
        for client in clients:
            client.stop()
        if not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
            server.join(timeout=5)


class MemoryVault(KeyringBackend):
    priority = 1

    def __init__(self):
        self.secrets = {}

    def set_password(self, service, username, password):
        self.secrets[(service, username)] = password

    def get_password(self, service, username):
        return self.secrets.get((service, username))

    def delete_password(self, service, username):
        try:
            del self.secrets[(service, username)]
        except KeyError as error:
            raise PasswordDeleteError from error


async def assert_registration_cannot_use_another_devices_id(address, cert, token, requested, signer):
    context = ssl.create_default_context(cafile=cert)
    reader, writer = await asyncio.open_connection(*address, ssl=context)
    try:
        hello = await receive(reader)
        claim = {"action": "register", "protocol": PROTOCOL, "deviceId": requested.device_id,
                 "certificate": requested.certificate}
        proof = signer.sign({"challenge": hello["challenge"], "request": claim})
        await send(writer, {"token": token, "signature": proof, "request": claim})
        assert await receive(reader) == {"error": "authentication"}
    finally:
        writer.close()
        await writer.wait_closed()


def until(condition, timeout=5):
    deadline = monotonic() + timeout
    while not condition():
        if monotonic() >= deadline:
            pytest.fail("relay did not reach its expected state")
        sleep(0.02)


def tls_certificate(directory):
    key = Ed25519PrivateKey.generate()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Tagfile test relay")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address("127.0.0.1"))]), critical=False)
        .sign(key, algorithm=None)
    )
    cert_path, key_path = directory / "relay.pem", directory / "relay.key"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return cert_path, key_path
