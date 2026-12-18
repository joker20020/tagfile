from base64 import b64decode, b64encode
from hashlib import sha256
from pathlib import Path
import socket
from threading import Event, RLock, Thread
from time import time
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from keyring.errors import KeyringError, PasswordDeleteError

from ..workspace.records import read_json, write_json
from .checkpoints import (
    Journal, acknowledgement, checkpoint, dominates, observed, validate_acknowledgement, validate_path,
)
from .discovery import Announcer, PORT as DISCOVERY_PORT, discover
from .identity import Identity, fingerprint, public_key, verify
from .membership import active, issue, uuid_string, validate, writer_state
from .protocol import PeerServer, VERSION, call, connect
from .relay import RELAY_CREDENTIAL_SERVICE, RelayClient, credentials_backend, endpoint
from .replica import Replica
from .transfer import validate_digest


class SyncService:
    def __init__(self, device_dir, lookup_store, *, tombstone_retention=30 * 24 * 60 * 60, relay_credentials=None):
        self.directory = Path(device_dir).resolve() / "sync"
        self.lookup_store = lookup_store
        self.tombstone_retention = tombstone_retention
        self._lock = RLock()
        self._device = None
        self._server = None
        self._announcer = None
        self._maintenance_stop = None
        self._bootstrap_offers = {}
        self._connections = {}
        self._relay_credentials = relay_credentials
        self._relay_client = None
        self._relay_peer_server = None
        self._relay_loaded = False
        self._relay_error = None

    @property
    def device(self):
        with self._lock:
            if self._device is None:
                self._device = Identity(self.directory)
            return self._device

    def identity(self):
        return {"deviceId": self.device.device_id, "certificate": self.device.certificate}

    def _peers(self):
        path = self.directory / "peers.json"
        return read_json(path) if path.exists() else {}

    def peers(self):
        with self._lock:
            return list(self._peers().values())

    def pair(self, certificate, fingerprint, host="", port=0, *, relay=False):
        actual = self._certificate_id(certificate)
        if (actual != fingerprint or actual == self.device.device_id or type(relay) is not bool
                or not isinstance(host, str) or type(port) is not int
                or (not relay and (not 0 < len(host) <= 253 or not 0 < port < 65536))):
            raise ValueError("设备指纹或地址无效")
        record = {"deviceId": actual, "certificate": certificate, "host": host, "port": port}
        if relay:
            record.update(host="", port=0, relay=True)
        with self._lock:
            peers = self._peers()
            peers[actual] = record
            write_json(self.directory / "peers.json", peers)
        return record

    @staticmethod
    def _certificate_id(certificate):
        return fingerprint(public_key(certificate))

    def _peer(self, id_):
        with self._lock:
            peer = self._peers().get(id_)
            if peer is None:
                raise PermissionError("设备尚未配对")
            return peer

    def _connect_peer(self, peer):
        if not peer.get("relay"):
            return connect(self.device, peer)
        self._restore_relay()
        with self._lock:
            return connect(self.device, peer, relay=self._relay_client)

    def _relay_settings(self):
        path = self.directory / "relay.json"
        return read_json(path) if path.is_file() else {}

    def _vault(self):
        if self._relay_credentials is None:
            self._relay_credentials = credentials_backend()
        return self._relay_credentials

    def _allows_relay_peer(self, device_id):
        with self._lock:
            return device_id in self._peers()

    def _make_relay(self, settings, token):
        server = self._relay_peer_server
        if server is not None:
            return RelayClient(self.device, settings["url"], token, server.server_address,
                               self._allows_relay_peer, settings.get("caFile"))
        server = PeerServer(("127.0.0.1", 0), self)
        try:
            client = RelayClient(self.device, settings["url"], token, server.server_address,
                                 self._allows_relay_peer, settings.get("caFile"))
        except BaseException:
            server.server_close()
            raise
        self._relay_peer_server = server
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        if self._maintenance_stop is None:
            self._maintenance_stop = Event()
            Thread(target=self._maintenance, args=(self._maintenance_stop,), daemon=True).start()
        return client

    def _restore_relay(self):
        with self._lock:
            if self._relay_loaded:
                return
            self._relay_loaded = True
            try:
                settings = self._relay_settings()
                if not settings:
                    return
                token = self._vault().get_password(RELAY_CREDENTIAL_SERVICE, self.device.device_id)
                if not token:
                    self._relay_error = "请重新填写中继密钥。"
                    return
                self._relay_client = self._make_relay(settings, token)
                self._relay_client.start()
            except (OSError, ValueError, TypeError, KeyringError):
                self._relay_error = "无法读取中继配置、证书或系统凭据。"

    def configure_relay(self, url, token, *, ca_file=None):
        endpoint(url)
        settings = {"url": url.strip()}
        if ca_file:
            settings["caFile"] = str(Path(ca_file).resolve(strict=True))
        with self._lock:
            vault = self._vault()
            account = self.device.device_id
            previous_token = vault.get_password(RELAY_CREDENTIAL_SERVICE, account)
            if not token:
                current = self._relay_settings()
                if current.get("url") != settings["url"]:
                    raise ValueError("连接不同的中继需重新输入密钥")
                token = previous_token
            client = self._make_relay(settings, token)
            try:
                vault.set_password(RELAY_CREDENTIAL_SERVICE, account, token)
                write_json(self.directory / "relay.json", settings)
            except (OSError, KeyringError) as error:
                try:
                    if previous_token is None:
                        vault.delete_password(RELAY_CREDENTIAL_SERVICE, account)
                    else:
                        vault.set_password(RELAY_CREDENTIAL_SERVICE, account, previous_token)
                except KeyringError:
                    pass
                raise OSError("无法保存中继设置或系统凭据") from error
            previous = self._relay_client
            self._relay_client = client
            self._relay_loaded = True
            self._relay_error = None
            client.start()
        if previous is not None:
            previous.stop()
        return self.relay_status()

    def relay_status(self):
        self._restore_relay()
        with self._lock:
            try:
                settings = self._relay_settings()
            except (OSError, ValueError, TypeError):
                settings = {}
            client = self._relay_client
            return {"configured": bool(settings), "url": settings.get("url", ""),
                    "caFile": settings.get("caFile", ""), "connected": bool(client and client.connected),
                    "error": self._relay_error or (client.error if client else None)}

    def disable_relay(self):
        credential_error = None
        with self._lock:
            path = self.directory / "relay.json"
            had_settings = path.is_file()
            path.unlink(missing_ok=True)
            client, server = self._detach_relay()
            if had_settings:
                try:
                    self._vault().delete_password(RELAY_CREDENTIAL_SERVICE, self.device.device_id)
                except PasswordDeleteError:
                    pass
                except KeyringError as error:
                    credential_error = error
        self._close_relay(client, server)
        if credential_error is not None:
            raise OSError("中继已断开，但无法删除系统中的中继密钥") from credential_error
        return self.relay_status()

    def _detach_relay(self):
        client, server = self._relay_client, self._relay_peer_server
        self._relay_client = None
        self._relay_peer_server = None
        self._relay_loaded = True
        self._relay_error = None
        if self._server is None and self._maintenance_stop is not None:
            self._maintenance_stop.set()
            self._maintenance_stop = None
        return client, server

    @staticmethod
    def _close_relay(client, server):
        if client is not None:
            client.stop()
        if server is not None:
            server.shutdown()
            server.server_close()

    def unpair(self, device_id):
        with self._lock:
            peers = self._peers()
            peers.pop(device_id, None)
            write_json(self.directory / "peers.json", peers)
            self._disconnect(device_id)

    def _disconnect(self, device_id, *, service_listener=None):
        connections = self._connections.get(device_id, {})
        for channel, listener in list(connections.items()):
            if service_listener is not None and listener is not service_listener:
                continue
            connections.pop(channel)
            try:
                channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            channel.close()
        if not connections:
            self._connections.pop(device_id, None)

    def track_connection(self, peer, channel, listener):
        with self._lock:
            if peer not in self._peers():
                return False
            self._connections.setdefault(peer, {})[channel] = listener
            return True

    def untrack_connection(self, peer, channel):
        with self._lock:
            connections = self._connections.get(peer)
            if connections is not None:
                connections.pop(channel, None)
                if not connections:
                    self._connections.pop(peer, None)

    def server_context(self):
        with self._lock:
            return self.device.context([peer["certificate"] for peer in self._peers().values()], server=True)

    def listen(self, host="127.0.0.1", port=0):
        with self._lock:
            if self._server is None:
                self._server = PeerServer((host, port), self)
                Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
                if self._maintenance_stop is None:
                    self._maintenance_stop = Event()
                    Thread(target=self._maintenance, args=(self._maintenance_stop,), daemon=True).start()
            host, port = self._server.server_address
            return {"host": host, "port": port}

    def announce(self, port=DISCOVERY_PORT):
        with self._lock:
            if self._server is None:
                raise ValueError("请先启动同步监听")
            if self._announcer is None:
                host, tcp_port = self._server.server_address
                self._announcer = Announcer(host, port, tcp_port, self.device.device_id)
            return self._announcer.port

    def discover(self, timeout=1.0, *, host="255.255.255.255", port=DISCOVERY_PORT):
        return discover(self.device.device_id, timeout, host, port)

    def stop(self, *, relay=True):
        with self._lock:
            server = self._server
            announcer = self._announcer
            self._server = None
            self._announcer = None
            detached = self._detach_relay() if relay else (None, None)
            if self._relay_peer_server is None and self._maintenance_stop is not None:
                self._maintenance_stop.set()
                self._maintenance_stop = None
            if relay or server is not None:
                for peer in list(self._connections):
                    self._disconnect(peer, service_listener=None if relay else server)
        if announcer is not None:
            announcer.stop()
        if server is not None:
            server.shutdown()
            server.server_close()
        self._close_relay(*detached)

    def _space_dir(self, workspace_id):
        return self.directory / "spaces" / uuid_string(workspace_id)

    def _membership(self, workspace_id):
        path = self._space_dir(workspace_id) / "membership.json"
        if not path.exists():
            raise PermissionError("工作空间尚未共享")
        return read_json(path)

    def _save_membership(self, workspace_id, document):
        write_json(self._space_dir(workspace_id) / "membership.json", document)

    def _replica(self, workspace_id, store):
        try:
            document = self._membership(workspace_id)
        except PermissionError:
            document = None
        return Replica(self._space_dir(workspace_id), workspace_id, self.device, store, self.directory.parent, document)

    def _bootstrap_epoch(self, document):
        return writer_state(document["value"])["bootstrap"].get(self.device.device_id, 0)

    def _bootstrap_path(self, workspace_id):
        return self._space_dir(workspace_id) / "bootstrap.json"

    def _receipt_path(self, workspace_id, device_id):
        return self._space_dir(workspace_id) / "bootstraps" / f"{validate_digest(device_id)}.json"

    @staticmethod
    def _validate_receipt(receipt, workspace_id, device_id, document):
        value = receipt["value"]
        grants = document["value"]
        writers = writer_state(grants)
        epoch = writers["bootstrap"].get(device_id)
        if (not epoch or not active(document, device_id) or value["workspaceId"] != workspace_id
                or value["deviceId"] != device_id or value["epoch"] != epoch
                or value["actor"] != writers["actors"][device_id]):
            raise ValueError("重新引导回执与当前授权不匹配")
        validate_digest(value["checkpoint"])
        try:
            verify(grants["members"][grants["owner"]], value, receipt["signature"])
        except InvalidSignature as error:
            raise ValueError("重新引导回执签名无效") from error

    def _receipt(self, workspace_id, device_id, document):
        path = self._receipt_path(workspace_id, device_id)
        if not path.exists():
            return None
        receipt = read_json(path)
        try:
            self._validate_receipt(receipt, workspace_id, device_id, document)
        except ValueError:
            return None
        return receipt

    def _complete_bootstrap(self, workspace_id, peer, confirmation, document):
        grants = document["value"]
        writers = writer_state(grants)
        epoch = writers["bootstrap"].get(peer)
        if not epoch or self.device.device_id != grants["owner"]:
            return None
        current = self._receipt(workspace_id, peer, document)
        if current is not None:
            return current
        with self._lock:
            offer = self._bootstrap_offers.get((workspace_id, peer))
            value = confirmation["value"]
            if (offer is None or offer["epoch"] != epoch or value.get("bootstrapToken") != offer["token"]
                    or not dominates(value["frontier"], offer["frontier"])):
                raise PermissionError("对端需要先完成签发设备的检查点重新引导")
            proof = {"workspaceId": workspace_id, "deviceId": peer, "epoch": epoch,
                     "actor": writers["actors"][peer], "checkpoint": offer["digest"]}
            receipt = {"value": proof, "signature": self.device.sign(proof)}
            write_json(self._receipt_path(workspace_id, peer), receipt)
            del self._bootstrap_offers[(workspace_id, peer)]
            return receipt

    def _approved_bootstrap(self, workspace_id, store, document, device_id, epoch):
        path = self._bootstrap_path(workspace_id)
        approved = read_json(path) if path.exists() else {}
        if device_id != document["value"]["owner"] or approved != {"epoch": epoch, "root": str(store.root)}:
            raise PermissionError("请向空间签发设备重新加入，并绑定新的空目录")
        internal = store._internal
        if (any(item != internal for item in store.root.iterdir())
                or any(item.name != "workspace.json" and
                       not (item == store.index_path and item.is_file() and not item.is_symlink()
                            and item.stat().st_nlink == 1)
                       for item in internal.iterdir())):
            raise ValueError("重新加入所选目录已包含文件，请使用空目录")

    @staticmethod
    def _check_bootstrap_root(replica, epoch, *, writable=False):
        if writable and (replica.local.get("bootstrap", 0) < epoch or replica.local.get("bootstrapPending", False)):
            raise PermissionError("工作空间需要从签发设备重新引导")
        if epoch and replica.local.get("bootstrap", 0) >= epoch:
            root = replica.local.get("bootstrapRoot")
            if not root or Path(root) != replica.store.root:
                raise PermissionError("同步仅限重新引导时绑定的新目录，旧目录的文件保留在原处")

    def _confirmations(self, workspace_id):
        path = self._space_dir(workspace_id) / "confirmations.json"
        return read_json(path) if path.exists() else {}

    def _confirm(self, workspace_id, device_id, envelope, membership):
        validate_acknowledgement(envelope, device_id, membership)
        confirmations = self._confirmations(workspace_id)
        old = confirmations.get(device_id, {}).get("value", {})
        value = envelope["value"]
        if old.get("membershipVersion") == value["membershipVersion"] and any(
                value["frontier"].get(author, 0) < count for author, count in old["frontier"].items()):
            return
        confirmations[device_id] = envelope
        write_json(self._space_dir(workspace_id) / "confirmations.json", confirmations)

    def _collect(self, replica, document):
        if document["value"]["owner"] == self.device.device_id:
            replica.collect(document, self._confirmations(replica.workspace_id), self.tombstone_retention, int(time()))

    def _maintenance(self, stopping):
        while not stopping.wait(60):
            for path in (self.directory / "spaces").glob("*/membership.json"):
                if stopping.is_set():
                    return
                workspace_id = path.parent.name
                try:
                    store = self.lookup_store(workspace_id)
                    with store._lock:
                        document = self._membership(workspace_id)
                        if document["value"]["owner"] != self.device.device_id:
                            continue
                        replica = self._replica(workspace_id, store)
                        if replica.local["tombstoneTimes"] or set(replica.journal.retirements) - set(replica.local["purged"]):
                            replica.capture()
                            self._collect(replica, document)
                except (KeyError, OSError, ValueError):
                    continue

    def share(self, workspace_id, device_id):
        store = self.lookup_store(workspace_id)
        store._internal
        with store._lock, self._lock:
            peer = self._peer(device_id)
            try:
                membership = self._membership(workspace_id)
                current = membership["value"]
            except PermissionError:
                membership = None
                current = {"owner": self.device.device_id, "version": 0, "members": self.identity_members(), "revoked": {}}
            if current["owner"] != self.device.device_id:
                raise PermissionError("只有空间签发者可以授权")
            if device_id in current["members"] and device_id not in current["revoked"]:
                return {"workspaceId": workspace_id, "deviceId": device_id, "shared": True}
            if membership is not None:
                replica = self._replica(workspace_id, store)
                replica.capture()
                self._collect(replica, membership)
            members = {**current["members"], device_id: peer["certificate"]}
            revoked = current["revoked"].copy()
            writers = {key: value.copy() for key, value in writer_state(current).items()}
            version = current["version"] + 1
            actor = device_id
            rejoin = device_id in revoked
            if rejoin:
                actor = sha256(f"{workspace_id}/{device_id}/{version}".encode()).hexdigest()
                writers["bootstrap"][device_id] = version
            if len(writers["writers"]) >= 128:
                raise ValueError("工作空间已达到历史作者数量上限")
            writers["actors"][device_id] = actor
            writers["writers"][actor] = device_id
            revoked.pop(device_id, None)
            document = issue(self.device, workspace_id, version, members, revoked, writers)
            self._save_membership(workspace_id, document)
            return {"workspaceId": workspace_id, "deviceId": device_id, "shared": True, "rejoin": rejoin}

    def identity_members(self):
        return {self.device.device_id: self.device.certificate}

    def revoke(self, workspace_id, device_id):
        store = self.lookup_store(workspace_id)
        with store._lock, self._lock:
            current = self._membership(workspace_id)["value"]
            if current["owner"] != self.device.device_id or device_id == self.device.device_id:
                raise PermissionError("只有空间签发者可以撤销其他设备")
            if device_id not in current["members"]:
                raise ValueError("设备尚未获得此工作空间授权")
            if device_id in current["revoked"]:
                return {"workspaceId": workspace_id, "deviceId": device_id, "shared": False}
            frontier, _ = self._replica(workspace_id, store).journal.ready()
            writers = {key: value.copy() for key, value in writer_state(current).items()}
            actor = writers["actors"][device_id]
            cutoff = frontier.get(actor, 0)
            revoked = {**current["revoked"], device_id: cutoff}
            writers["sealed"][actor] = cutoff
            document = issue(self.device, workspace_id, current["version"] + 1, current["members"], revoked, writers)
            self._save_membership(workspace_id, document)
            self._bootstrap_offers.pop((workspace_id, device_id), None)
            self._disconnect(device_id)
            return {"workspaceId": workspace_id, "deviceId": device_id, "shared": False}

    def _receive_memberships(self, device_id, documents):
        shared = []
        with self._lock:
            for document in documents:
                value = document["value"]
                id_ = value["workspaceId"]
                try:
                    previous = self._membership(id_)
                except PermissionError:
                    previous = None
                if previous:
                    owner = previous["value"]["owner"]
                    certificate = previous["value"]["members"][owner]
                elif value["owner"] == device_id:
                    certificate = self._peer(device_id)["certificate"]
                else:
                    continue
                value = validate(document, certificate, id_)
                if previous and value["version"] < previous["value"]["version"]:
                    document = previous
                elif previous and value["version"] == previous["value"]["version"] and document != previous:
                    raise ValueError("空间成员名单版本重复但内容不同")
                elif active(document, self.device.device_id) or previous:
                    self._save_membership(id_, document)
                if active(document, self.device.device_id) and active(document, device_id):
                    shared.append(id_)
        return sorted(shared)

    def spaces(self, device_id):
        with self._connect_peer(self._peer(device_id)) as stream:
            return self._receive_memberships(device_id, call(stream, "spaces"))

    def accept(self, workspace_id, device_id, root):
        if workspace_id not in self.spaces(device_id):
            raise PermissionError("此设备未获得工作空间授权")
        root = Path(root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("请选择工作空间目录")
        if root.is_relative_to(self.directory.parent):
            raise ValueError("含有设备私有数据的目录不能作为同步工作空间")
        if any((parent / ".tagfile" / "workspace.json").is_file() for parent in root.parents):
            raise ValueError("该文件夹已经属于上一级工作空间")
        internal = root / ".tagfile"
        if internal.is_symlink() or internal.is_junction():
            raise ValueError("工作空间内部目录已被重定向")
        manifest = internal / "workspace.json"
        document = self._membership(workspace_id)
        epoch = self._bootstrap_epoch(document)
        approval = self._bootstrap_path(workspace_id)
        try:
            attached = self.lookup_store(workspace_id)
        except (KeyError, FileNotFoundError):
            attached = None
        rejoin = epoch > 0 and (attached is None or self._replica(workspace_id, attached).local.get("bootstrap", 0) < epoch)
        if rejoin:
            if device_id != document["value"]["owner"]:
                raise PermissionError("只有空间签发设备可以重新引导")
            approved = read_json(approval) if approval.exists() else {}
            retry = approved == {"epoch": epoch, "root": str(root)}
            if any(item != internal or not retry for item in root.iterdir()):
                raise ValueError("重新加入请选择新的空目录。旧目录的文件会保留在原处。")
            write_json(approval, {"epoch": epoch, "root": str(root)})
        if manifest.exists():
            if read_json(manifest).get("id") != workspace_id:
                raise ValueError("目录已经属于另一个工作空间")
        else:
            write_json(manifest, {"id": workspace_id, "version": 1})
        return {"workspaceId": workspace_id, "rejoin": rejoin}

    def _authorize(self, workspace_id, peer):
        with self._lock:
            self._peer(peer)
            document = self._membership(workspace_id)
            if not active(document, peer) or not active(document, self.device.device_id):
                raise PermissionError("设备没有此工作空间的授权")
            return document

    def _dispatch_spaces(self, peer):
        with self._lock:
            self._peer(peer)
            result = []
            for path in (self.directory / "spaces").glob("*/membership.json"):
                document = read_json(path)
                if peer in document["value"]["members"]:
                    result.append(document)
            return result

    def dispatch(self, peer, request):
        operation = request["op"]
        if operation == "spaces":
            return self._dispatch_spaces(peer)
        workspace_id = request["workspaceId"]
        self._authorize(workspace_id, peer)
        try:
            store = self.lookup_store(workspace_id)
        except KeyError as error:
            raise PermissionError("工作空间尚未绑定到目录") from error
        with store._lock:
            document = self._authorize(workspace_id, peer)
            replica = self._replica(workspace_id, store)
            epoch = self._bootstrap_epoch(document)
            self._check_bootstrap_root(replica, epoch)
            if (replica.local.get("bootstrap", 0) < epoch
                    or replica.local.get("bootstrapPending", False)):
                raise PermissionError("工作空间需要从签发设备重新引导")
            peer_epoch = writer_state(document["value"])["bootstrap"].get(peer)
            if operation == "bootstrapReceipt":
                receipt = request["receipt"]
                self._validate_receipt(receipt, workspace_id, peer, document)
                write_json(self._receipt_path(workspace_id, peer), receipt)
                return True
            if (operation in {"offer", "offerRetirement", "put", "retain", "release"}
                    and peer_epoch and self._receipt(workspace_id, peer, document) is None):
                raise PermissionError("对端尚未完成空间签发者要求的重新引导")
            if operation == "begin":
                replica.capture()
                self._collect(replica, document)
                frontier, records = replica.journal.ready()
                summary = checkpoint(frontier, records)
                statement = {"workspaceId": workspace_id, "membershipVersion": document["value"]["version"],
                             "checkpoint": summary, "retirements": sorted(replica.journal.retirements)}
                if (peer_epoch and document["value"]["owner"] == self.device.device_id
                        and self._receipt(workspace_id, peer, document) is None):
                    token = str(uuid4())
                    with self._lock:
                        self._bootstrap_offers[(workspace_id, peer)] = {"epoch": peer_epoch, "token": token, **summary}
                    statement["bootstrapToken"] = token
                return {"value": statement, "signature": self.device.sign(statement)}
            if operation == "retirement":
                return replica.journal.retirements[uuid_string(request["entryId"])]
            if operation == "offerRetirement":
                replica.journal.retire(request["proof"], document)
                replica.journal.save()
                return True
            if operation == "record":
                actor = validate_digest(request["actor"])
                sequence = request["sequence"]
                if type(sequence) is not int or sequence <= 0:
                    raise ValueError("操作序号无效")
                frontier, _ = replica.journal.ready()
                if sequence > frontier.get(actor, 0):
                    raise PermissionError("变更记录未被已验证检查点接纳")
                return replica.journal.dots[(actor, sequence)]
            if operation == "offer":
                replica.receive(request["envelope"], document)
                replica.journal.save()
                return True
            if operation == "block":
                digest = validate_digest(request["digest"])
                if not replica.authorizes_block(digest):
                    raise PermissionError("该内容块不属于工作空间")
                try:
                    return b64encode(replica.blocks.get(digest)).decode("ascii")
                except FileNotFoundError:
                    return None
            if operation == "needed":
                return replica.needed()[:256]
            if operation == "put":
                digest = validate_digest(request["digest"])
                if not replica.authorizes_block(digest):
                    raise PermissionError("没有匹配的内容清单")
                replica.blocks.put(digest, b64decode(request["data"], validate=True))
                return True
            if operation == "finish":
                replica.apply()
                return acknowledgement(replica.journal, document)
            if operation == "ack":
                confirmation = request["confirmation"]
                validate_acknowledgement(confirmation, peer, document)
                receipt = self._complete_bootstrap(workspace_id, peer, confirmation, document)
                self._confirm(workspace_id, peer, confirmation, document)
                self._collect(replica, document)
                return {"retirements": sorted(replica.journal.retirements), "bootstrapReceipt": receipt}
            if operation == "retain":
                claim = {
                    "workspaceId": workspace_id, "requester": peer, "holder": self.device.device_id,
                    "entryId": uuid_string(request["entryId"]), "sha256": validate_digest(request["sha256"]),
                    "leaseId": uuid_string(request["leaseId"]), "membershipVersion": document["value"]["version"],
                }
                replica.capture()
                try:
                    replica.retain(claim)
                except (FileNotFoundError, ValueError):
                    return None
                return {"value": claim, "signature": self.device.sign(claim)}
            if operation == "release":
                replica.release(uuid_string(request["leaseId"]), peer)
                return True
        raise ValueError("同步命令不受支持")

    def set_policy(self, workspace_id, directory, download):
        validate_path(directory, empty=True)
        if type(download) is not bool:
            raise ValueError("接收规则无效")
        store = self.lookup_store(workspace_id)
        with store._lock:
            replica = self._replica(workspace_id, store)
            replica.local["rules"][directory] = download
            replica.save()
        return {"workspaceId": workspace_id, "directory": directory, "download": download}

    def status(self, workspace_id):
        store = self.lookup_store(workspace_id)
        with store._lock:
            status = self._replica(workspace_id, store).report()
            try:
                document = self._membership(workspace_id)
            except PermissionError:
                status["confirmations"] = {}
            else:
                version = document["value"]["version"]
                status["confirmations"] = {
                    peer: entry for peer, entry in self._confirmations(workspace_id).items()
                    if active(document, peer) and entry["value"]["membershipVersion"] == version
                }
            return status

    def conflicts(self, workspace_id):
        return self.status(workspace_id)["conflicts"]

    def evict(self, workspace_id, entry_id, device_id):
        uuid_string(entry_id)
        store = self.lookup_store(workspace_id)
        result = {"workspaceId": workspace_id, "entryId": entry_id, "evicted": True}
        with store._lock:
            replica = self._replica(workspace_id, store)
            self._check_bootstrap_root(replica, self._bootstrap_epoch(self._membership(workspace_id)), writable=True)
            replica.capture()
            prior = replica.local["evicted"].get(entry_id)
            if prior is not None and entry_id not in replica.local["physical"]:
                return {**result, "holder": prior["confirmation"]["value"]["holder"]}
            body = replica.local_body(entry_id)
            replica.can_evict(body["manifest"])
        peer = self._peer(device_id)
        digest = body["manifest"]["sha256"]
        lease_id = str(uuid4())
        with self._connect_peer(peer) as stream:
            memberships = self._receive_memberships(device_id, call(stream, "spaces"))
            if workspace_id not in memberships:
                raise PermissionError("未获得工作空间同步授权")
            confirmation = call(stream, "retain", workspaceId=workspace_id, entryId=entry_id, sha256=digest,
                                leaseId=lease_id)
            if confirmation is None:
                raise ValueError("对端没有可保留的正文版本，已保留本机副本")
            with store._lock:
                document = self._authorize(workspace_id, device_id)
                expected = {
                    "workspaceId": workspace_id, "requester": self.device.device_id, "holder": device_id,
                    "entryId": entry_id, "sha256": digest, "leaseId": lease_id,
                    "membershipVersion": document["value"]["version"],
                }
                if confirmation["value"] != expected:
                    raise ValueError("对端正文保留确认不匹配")
                try:
                    verify(peer["certificate"], expected, confirmation["signature"])
                except InvalidSignature as error:
                    raise ValueError("对端正文保留签名无效") from error
                self._replica(workspace_id, store).evict(entry_id, body, confirmation)
        return {**result, "holder": device_id}

    def resolve(self, workspace_id, conflict_id, candidate):
        store = self.lookup_store(workspace_id)
        with store._lock:
            replica = self._replica(workspace_id, store)
            try:
                document = self._membership(workspace_id)
            except PermissionError:
                pass
            else:
                self._check_bootstrap_root(replica, self._bootstrap_epoch(document), writable=True)
            replica.capture()
            _, conflicts = replica.project()
            conflict = next((item for item in conflicts if item["id"] == conflict_id), None)
            if conflict is None:
                raise ValueError("冲突已处理或不再存在")
            choice = next((item for item in conflict["candidates"] if item["id"] == candidate), None)
            if choice is None:
                raise ValueError("冲突候选不存在")
            replica.journal.append(conflict["entryId"], {conflict["property"]: choice["value"]})
            replica.apply()
        return {"workspaceId": workspace_id, "id": conflict_id, "resolved": True}

    def sync(self, workspace_id, device_id, *, entry_id=None, progress=lambda: None):
        peer = self._peer(device_id)
        store = self.lookup_store(workspace_id)
        if entry_id is not None:
            uuid_string(entry_id)
        received = sent = count = 0
        bootstrapped = False
        with self._connect_peer(peer) as stream:
            shared = self._receive_memberships(device_id, call(stream, "spaces"))
            if workspace_id not in shared:
                raise PermissionError("未获得工作空间同步授权")

            def request(operation, **params):
                progress()
                self._authorize(workspace_id, device_id)
                return call(stream, operation, workspaceId=workspace_id, **params)

            with store._lock:
                replica = self._replica(workspace_id, store)
                document = self._authorize(workspace_id, device_id)
                epoch = self._bootstrap_epoch(document)
                self._check_bootstrap_root(replica, epoch)
                needs_checkpoint = replica.local.get("bootstrap", 0) < epoch
                bootstrapped = needs_checkpoint or replica.local.get("bootstrapPending", False)
                if needs_checkpoint:
                    self._approved_bootstrap(workspace_id, store, document, device_id, epoch)
                    replica.journal = Journal(replica.journal.path, workspace_id, self.device, document, empty=True)
                elif bootstrapped:
                    if device_id != document["value"]["owner"]:
                        raise PermissionError("请继续从空间签发设备重新引导")
                else:
                    replica.capture()
                local_frontier, local_records = replica.journal.ready()
            if epoch and not bootstrapped:
                receipt = self._receipt(workspace_id, self.device.device_id, document)
                if receipt is None:
                    raise PermissionError("工作空间缺少完整的重新引导回执")
                request("bootstrapReceipt", receipt=receipt)
            response = request("begin")
            statement = response["value"]
            summary = statement["checkpoint"]
            try:
                verify(peer["certificate"], statement, response["signature"])
            except InvalidSignature as error:
                raise ValueError("同步检查点签名无效") from error
            if statement["workspaceId"] != workspace_id or statement["membershipVersion"] != document["value"]["version"]:
                raise ValueError("同步检查点的工作空间或成员版本不匹配")
            remote_retirements = statement["retirements"]
            if not isinstance(remote_retirements, list) or len(remote_retirements) > 100_000:
                raise ValueError("同步墓碑检查点超出收取上限")
            for id_ in set(remote_retirements) - replica.journal.retirements.keys():
                proof = request("retirement", entryId=uuid_string(id_))
                if proof["value"]["entryId"] != id_:
                    raise ValueError("墓碑清理证明的条目不匹配")
                if needs_checkpoint:
                    replica.journal.retire(proof, document)
                else:
                    with store._lock:
                        replica = self._replica(workspace_id, store)
                        replica.journal.retire(proof, document)
                        replica.journal.save()
            frontier = summary["frontier"]
            if not isinstance(frontier, dict) or len(frontier) > 128:
                raise ValueError("同步检查点无效")
            if sum(max(0, value - local_frontier.get(key, 0))
                   for key, value in frontier.items() if type(value) is int) > 100_000:
                raise ValueError("同步检查点超出单次接收上限")
            for actor, sequence in frontier.items():
                if type(sequence) is not int or not 0 < sequence <= (2**53 - 1):
                    raise ValueError("同步检查点无效")
                for index in range(local_frontier.get(actor, 0) + 1, sequence + 1):
                    envelope = request("record", actor=actor, sequence=index)
                    if needs_checkpoint:
                        replica.receive(envelope, document)
                    else:
                        with store._lock:
                            replica = self._replica(workspace_id, store)
                            replica.receive(envelope, self._membership(workspace_id))
                            replica.journal.save()
                    count += 1
            with store._lock:
                if not needs_checkpoint:
                    replica = self._replica(workspace_id, store)
                actual_frontier, records = replica.journal.ready()
                if not dominates(actual_frontier, frontier) or checkpoint(frontier, records) != summary:
                    raise ValueError("同步检查点不完整或与本机已接收记录不一致")
                if needs_checkpoint:
                    if document != self._authorize(workspace_id, device_id):
                        raise PermissionError("检查点准备期间空间授权发生变更")
                    self._approved_bootstrap(workspace_id, store, document, device_id, epoch)
                    replica.local.update(physical={}, copies={}, evicted={}, releases={}, metadataReady=False,
                                         purged=[], tombstoneTimes={}, bootstrap=epoch, bootstrapPending=True,
                                         bootstrapRoot=str(store.root))
                    replica.save()
                missing = replica.needed(entry_id)
                new_retirements = [proof for key, proof in replica.journal.retirements.items() if key not in remote_retirements]
            for proof in new_retirements:
                request("offerRetirement", proof=proof)
            for envelope in local_records:
                if not observed(envelope["value"], frontier):
                    request("offer", envelope=envelope)
            for digest in missing:
                encoded = request("block", digest=digest)
                if encoded is None:
                    continue
                block = b64decode(encoded, validate=True)
                replica.blocks.put(digest, block)
                received += len(block)
            while not bootstrapped and (batch := request("needed")):
                advanced = False
                for digest in batch:
                    try:
                        block = replica.blocks.get(digest)
                    except FileNotFoundError:
                        continue
                    request("put", digest=digest, data=b64encode(block).decode("ascii"))
                    sent += len(block)
                    advanced = True
                if not advanced:
                    break
            confirmation = request("finish")
            with store._lock:
                replica = self._replica(workspace_id, store)
                document = self._authorize(workspace_id, device_id)
                self._confirm(workspace_id, device_id, confirmation, document)
                replica.apply(entry_id)
                status = replica.report()
                token = statement.get("bootstrapToken") if bootstrapped else None
                local_confirmation = acknowledgement(replica.journal, document, token)
                releases = [lease_id for lease_id, holder in replica.local["releases"].items() if holder == device_id]
            ack = request("ack", confirmation=local_confirmation)
            if bootstrapped:
                receipt = ack["bootstrapReceipt"]
                if receipt is None:
                    raise PermissionError("空间签发设备未确认重新引导")
                self._validate_receipt(receipt, workspace_id, self.device.device_id, document)
                with store._lock:
                    write_json(self._receipt_path(workspace_id, self.device.device_id), receipt)
                    replica = self._replica(workspace_id, store)
                    replica.local["bootstrapPending"] = False
                    replica.save()
            collected = ack["retirements"]
            for id_ in set(collected) - replica.journal.retirements.keys():
                proof = request("retirement", entryId=uuid_string(id_))
                if proof["value"]["entryId"] != id_:
                    raise ValueError("墓碑清理证明的条目不匹配")
                with store._lock:
                    replica = self._replica(workspace_id, store)
                    replica.journal.retire(proof, document)
                    replica.journal.save()
                    replica.purge_retired()
            for lease_id in releases:
                request("release", leaseId=lease_id)
                with store._lock:
                    replica = self._replica(workspace_id, store)
                    replica.local["releases"].pop(lease_id, None)
                    replica.save()
        return {"workspaceId": workspace_id, "version": VERSION, "receivedBytes": received,
                "sentBytes": sent, "receivedRecords": count,
                "contentReady": status["contentReady"], "metadataReady": status["metadataReady"],
                "pending": status["pending"], "conflicts": status["conflicts"], "bootstrapped": bootstrapped}
