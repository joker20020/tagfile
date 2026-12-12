from base64 import b64decode, b64encode
from pathlib import Path
import socket
from threading import RLock, Thread
from uuid import uuid4

from cryptography.exceptions import InvalidSignature

from ..workspace.records import read_json, write_json
from .checkpoints import (
    acknowledgement, checkpoint, observed, validate_acknowledgement, validate_path,
)
from .discovery import Announcer, PORT as DISCOVERY_PORT, discover
from .identity import Identity, fingerprint, public_key, verify
from .membership import active, issue, uuid_string, validate
from .protocol import PeerServer, VERSION, call, connect
from .replica import Replica
from .transfer import validate_digest


class SyncService:
    def __init__(self, device_dir, lookup_store):
        self.directory = Path(device_dir).resolve() / "sync"
        self.lookup_store = lookup_store
        self._lock = RLock()
        self._device = None
        self._server = None
        self._announcer = None
        self._connections = {}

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

    def pair(self, certificate, fingerprint, host, port):
        actual = self._certificate_id(certificate)
        if (actual != fingerprint or actual == self.device.device_id or not isinstance(host, str)
                or not 0 < len(host) <= 253 or type(port) is not int or not 0 < port < 65536):
            raise ValueError("设备指纹或地址无效")
        record = {"deviceId": actual, "certificate": certificate, "host": host, "port": port}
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

    def unpair(self, device_id):
        with self._lock:
            peers = self._peers()
            peers.pop(device_id, None)
            write_json(self.directory / "peers.json", peers)
            self._disconnect(device_id)

    def _disconnect(self, device_id):
        for channel in self._connections.pop(device_id, ()):
            try:
                channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            channel.close()

    def track_connection(self, peer, channel):
        with self._lock:
            if peer not in self._peers():
                return False
            self._connections.setdefault(peer, set()).add(channel)
            return True

    def untrack_connection(self, peer, channel):
        with self._lock:
            self._connections.get(peer, set()).discard(channel)

    def server_context(self):
        with self._lock:
            return self.device.context([peer["certificate"] for peer in self._peers().values()], server=True)

    def listen(self, host="127.0.0.1", port=0):
        with self._lock:
            if self._server is None:
                self._server = PeerServer((host, port), self)
                Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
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

    def stop(self):
        with self._lock:
            server = self._server
            announcer = self._announcer
            self._server = None
            self._announcer = None
            for peer in list(self._connections):
                self._disconnect(peer)
        if announcer is not None:
            announcer.stop()
        if server is not None:
            server.shutdown()
            server.server_close()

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
        return Replica(self._space_dir(workspace_id), workspace_id, self.device, store, self.directory.parent)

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

    def share(self, workspace_id, device_id):
        store = self.lookup_store(workspace_id)
        store._internal
        with self._lock:
            peer = self._peer(device_id)
            try:
                current = self._membership(workspace_id)["value"]
            except PermissionError:
                current = {"owner": self.device.device_id, "version": 0, "members": self.identity_members(), "revoked": {}}
            if current["owner"] != self.device.device_id:
                raise PermissionError("只有空间签发者可以授权")
            members = {**current["members"], device_id: peer["certificate"]}
            revoked = current["revoked"].copy()
            revoked.pop(device_id, None)
            document = issue(self.device, workspace_id, current["version"] + 1, members, revoked)
            self._save_membership(workspace_id, document)
            return {"workspaceId": workspace_id, "deviceId": device_id, "shared": True}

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
            frontier, _ = self._replica(workspace_id, store).journal.ready()
            revoked = {**current["revoked"], device_id: frontier.get(device_id, 0)}
            document = issue(self.device, workspace_id, current["version"] + 1, current["members"], revoked)
            self._save_membership(workspace_id, document)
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
        with connect(self.device, self._peer(device_id)) as stream:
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
        if manifest.exists():
            if read_json(manifest).get("id") != workspace_id:
                raise ValueError("目录已经属于另一个工作空间")
        else:
            write_json(manifest, {"id": workspace_id, "version": 1})
        return {"workspaceId": workspace_id}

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
            if operation == "begin":
                replica.capture()
                frontier, records = replica.journal.ready()
                summary = checkpoint(frontier, records)
                return {"checkpoint": summary, "signature": self.device.sign(summary)}
            if operation == "record":
                actor = validate_digest(request["actor"])
                sequence = request["sequence"]
                if type(sequence) is not int or sequence <= 0:
                    raise ValueError("操作序号无效")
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
                self._confirm(workspace_id, peer, request["confirmation"], document)
                return True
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
            replica.capture()
            prior = replica.local["evicted"].get(entry_id)
            if prior is not None and entry_id not in replica.local["physical"]:
                return {**result, "holder": prior["confirmation"]["value"]["holder"]}
            body = replica.local_body(entry_id)
            replica.can_evict(body["manifest"])
        peer = self._peer(device_id)
        digest = body["manifest"]["sha256"]
        lease_id = str(uuid4())
        with connect(self.device, peer) as stream:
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
        with connect(self.device, peer) as stream:
            shared = self._receive_memberships(device_id, call(stream, "spaces"))
            if workspace_id not in shared:
                raise PermissionError("未获得工作空间同步授权")

            def request(operation, **params):
                progress()
                self._authorize(workspace_id, device_id)
                return call(stream, operation, workspaceId=workspace_id, **params)

            with store._lock:
                replica = self._replica(workspace_id, store)
                replica.capture()
                local_frontier, local_records = replica.journal.ready()
            response = request("begin")
            summary = response["checkpoint"]
            try:
                verify(peer["certificate"], summary, response["signature"])
            except InvalidSignature as error:
                raise ValueError("同步检查点签名无效") from error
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
                    with store._lock:
                        replica = self._replica(workspace_id, store)
                        replica.receive(envelope, self._membership(workspace_id))
                        replica.journal.save()
                    count += 1
            with store._lock:
                replica = self._replica(workspace_id, store)
                _, records = replica.journal.ready()
                if checkpoint(frontier, records) != summary:
                    raise ValueError("同步检查点不完整或与本机已接收记录不一致")
                missing = replica.needed(entry_id)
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
            while batch := request("needed"):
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
                local_confirmation = acknowledgement(replica.journal, document)
                releases = [lease_id for lease_id, holder in replica.local["releases"].items() if holder == device_id]
            request("ack", confirmation=local_confirmation)
            for lease_id in releases:
                request("release", leaseId=lease_id)
                with store._lock:
                    replica = self._replica(workspace_id, store)
                    replica.local["releases"].pop(lease_id, None)
                    replica.save()
        return {"workspaceId": workspace_id, "version": VERSION, "receivedBytes": received,
                "sentBytes": sent, "receivedRecords": count,
                "contentReady": status["contentReady"], "metadataReady": status["metadataReady"],
                "pending": status["pending"], "conflicts": status["conflicts"]}
