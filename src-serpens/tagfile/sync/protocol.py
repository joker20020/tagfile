from contextlib import contextmanager
import json
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import struct
from threading import BoundedSemaphore

from .identity import canonical


VERSION = [1, 1]
FEATURES = ["signed-journal", "sha256-fixed-1m", "selective-content", "retired-history", "rejoin-receipt"]
MAX_FRAME = 8 * 1024 * 1024
TIMEOUT = 15


def read_message(stream):
    header = stream.read(4)
    if not header:
        raise EOFError
    if len(header) != 4:
        raise OSError("同步消息头不完整")
    size = struct.unpack("!I", header)[0]
    if not 0 < size <= MAX_FRAME:
        raise ValueError("同步消息长度无效")
    payload = stream.read(size)
    if len(payload) != size:
        raise OSError("同步消息不完整")
    def deny_duplicates(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("同步消息包含重复字段")
        return result
    data = json.loads(payload, object_pairs_hook=deny_duplicates, parse_constant=lambda _: None)
    if not isinstance(data, dict):
        raise ValueError("同步消息必须是对象")
    return data


def write_message(stream, value):
    data = canonical(value)
    if len(data) > MAX_FRAME:
        raise ValueError("同步消息超出长度限制")
    stream.write(struct.pack("!I", len(data)))
    stream.write(data)
    stream.flush()


def call(stream, operation, **parameters):
    write_message(stream, {"op": operation, **parameters})
    try:
        response = read_message(stream)
    except EOFError as error:
        raise OSError("对端在完成同步请求前断开连接") from error
    if "error" in response:
        if response.get("code") == "denied":
            raise PermissionError(response["error"])
        raise ValueError(response["error"])
    return response["value"]


def compatible(version, features):
    return (isinstance(version, list) and len(version) == 2 and type(version[0]) is int
            and version[0] == VERSION[0] and type(version[1]) is int and isinstance(features, list)
            and all(feature in features for feature in FEATURES))


@contextmanager
def connect(identity, peer, *, relay=None):
    if peer.get("relay") and relay is None:
        raise ConnectionError("请先连接 WAN 同步中继")
    channel_source = (relay.dial(peer["deviceId"], TIMEOUT) if peer.get("relay")
                      else socket.create_connection((peer["host"], peer["port"]), timeout=TIMEOUT))
    with channel_source as raw:
        with identity.context([peer["certificate"]], server=False).wrap_socket(raw) as channel:
            if identity.authenticated(channel) != peer["deviceId"]:
                raise PermissionError("设备证书与配对指纹不匹配")
            with channel.makefile("rwb") as stream:
                peer_info = call(stream, "hello", version=VERSION, features=FEATURES)
                if not isinstance(peer_info, dict) or not compatible(peer_info.get("version"), peer_info.get("features")):
                    raise ValueError("同步协议版本或必要特性不兼容，请更新设备。")
                yield stream


class PeerHandler(BaseRequestHandler):
    def handle(self):
        service = self.server.service
        self.request.settimeout(TIMEOUT)
        try:
            with service.server_context().wrap_socket(self.request, server_side=True) as channel:
                peer = service.device.authenticated(channel)
                if not service.track_connection(peer, channel, self.server):
                    return
                try:
                    with channel.makefile("rwb") as stream:
                        self.exchange(service, stream, peer)
                finally:
                    service.untrack_connection(peer, channel)
        except (EOFError, OSError, ValueError, RecursionError):
            return

    def exchange(self, service, stream, peer):
        request = read_message(stream)
        version = request.get("version")
        features = request.get("features")
        if request.get("op") != "hello" or not compatible(version, features):
            write_message(stream, {"error": "同步协议版本或必要特性不兼容，请更新设备。"})
            return
        write_message(stream, {"value": {"version": VERSION, "features": FEATURES}})
        while True:
            request = read_message(stream)
            try:
                response = {"value": service.dispatch(peer, request)}
            except PermissionError:
                response = {"error": "当前设备没有空间同步权限", "code": "denied"}
            except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
                response = {"error": "同步请求或签名无效"}
            except OSError:
                response = {"error": "无法读取或写入同步数据"}
            write_message(stream, response)


class PeerServer(ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 16

    def __init__(self, address, service):
        self.service = service
        self.clients = BoundedSemaphore(16)
        super().__init__(address, PeerHandler)

    def process_request(self, request, client_address):
        if not self.clients.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.clients.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.clients.release()
