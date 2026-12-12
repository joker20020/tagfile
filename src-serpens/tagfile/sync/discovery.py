from ipaddress import IPv4Address
import secrets
import socket
import struct
from threading import Thread
from time import monotonic


PORT = 43978
QUERY = b"Tagfile/discover/1\0"
REPLY = b"Tagfile/address/1\0"
NONCE_SIZE = 16
PROBE_SIZE = 128


class Announcer:
    def __init__(self, host, udp_port, tcp_port, device_id):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind((host, udp_port))
            self.socket.settimeout(0.25)
            self.port = self.socket.getsockname()[1]
        except OSError:
            self.socket.close()
            raise
        self.payload = bytes.fromhex(device_id) + struct.pack("!H", tcp_port)
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while True:
            try:
                data, address = self.socket.recvfrom(PROBE_SIZE + 1)
                if len(data) != PROBE_SIZE or not data.startswith(QUERY):
                    continue
                origin = IPv4Address(address[0])
                if not (origin.is_private or origin.is_link_local or origin.is_loopback):
                    continue
                nonce = data[len(QUERY):len(QUERY) + NONCE_SIZE]
                self.socket.sendto(REPLY + nonce + self.payload, address)
            except (socket.timeout, ConnectionResetError):
                continue
            except OSError:
                break

    def stop(self):
        self.socket.close()
        self.thread.join(timeout=0.5)


def discover(device_id, timeout, host, port):
    if not 0.05 <= timeout <= 5 or type(port) is not int or not 0 < port < 65536:
        raise ValueError("局域网发现超时或端口无效")
    deadline = monotonic() + timeout
    nonce = secrets.token_bytes(NONCE_SIZE)
    request = (QUERY + nonce).ljust(PROBE_SIZE, b"\0")
    header = REPLY + nonce
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as channel:
        channel.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        channel.sendto(request, (host, port))
        remaining = deadline - monotonic()
        while remaining > 0:
            channel.settimeout(remaining)
            try:
                data, address = channel.recvfrom(PROBE_SIZE + 1)
            except (socket.timeout, ConnectionResetError):
                break
            finally:
                remaining = deadline - monotonic()
            if not data.startswith(header) or len(data) != len(header) + 34:
                continue
            id_ = data[len(header):-2].hex()
            tcp_port = struct.unpack("!H", data[-2:])[0]
            if id_ != device_id and tcp_port:
                found[(id_, address[0], tcp_port)] = {"deviceId": id_, "host": address[0], "port": tcp_port}
    return [found[key] for key in sorted(found)]
