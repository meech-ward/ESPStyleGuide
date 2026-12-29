"""Read transient QVGA test-pattern previews. Only status and frame metadata leave the reader."""

import base64
import hashlib
import secrets
import socket
import struct

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
STATUS = (b"BUSY", b"NO_MEMORY", b"WAIT")
MAX_MESSAGE = 8 + 65536


def _metadata(data):
    if len(data) < 12 or data[8:10] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        raise ValueError("Missing JPEG boundaries")

    # Check the baseline frame header before the scan. Never decode the pixels.
    pos = 10
    while pos + 4 <= len(data) - 2 and data[pos] == 0xff:
        marker, length = struct.unpack_from("!BH", data, pos + 1)
        if marker == 0xda or length < 2 or pos + 2 + length > len(data) - 2:
            break
        if marker == 0xc0:
            if length < 11:
                break
            bits, height, width, channels = struct.unpack_from("!BHHB", data, pos + 4)
            if (bits, height, width) != (8, 240, 320) or length != 8 + 3 * channels:
                raise ValueError("Unexpected JPEG dimensions or component layout")
            seq, age_ms = struct.unpack_from("!II", data)
            return {"seq": seq, "age_ms": age_ms, "bytes": len(data) - 8}
        pos += 2 + length
    raise ValueError("Missing baseline JPEG header")


def _upgrade(sock, stream, host, port):
    key = base64.b64encode(secrets.token_bytes(16))
    sock.sendall(b"GET /preview HTTP/1.1\r\nHost: " + f"{host}:{port}".encode("ascii") +
                 b"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n")
    status = stream.readline(512)
    if not status:
        raise EOFError("Closed during WebSocket upgrade")
    if not status.startswith(b"HTTP/1.1 101 "):
        raise ValueError("WebSocket upgrade refused")
    headers = {}
    for _ in range(32):
        line = stream.readline(512)
        if line == b"\r\n":
            break
        name, sep, value = line.partition(b":")
        if not sep or not line.endswith(b"\r\n"):
            raise ValueError("Incomplete upgrade header")
        headers[name.lower()] = value.strip()
    else:
        raise ValueError("Too many upgrade headers")
    expected = base64.b64encode(hashlib.sha1(key + GUID).digest())
    tokens = headers.get(b"connection", b"").lower().split(b",")
    if (headers.get(b"upgrade", b"").lower() != b"websocket" or
            not any(token.strip() == b"upgrade" for token in tokens) or
            headers.get(b"sec-websocket-accept") != expected):
        raise ValueError("Invalid WebSocket acknowledgement")


class Viewer:
    """One NEXT request per reply. Call request and receive separately to pause a reader."""

    def __init__(self, host, port=8131, timeout=4, *, receive_buffer=None):
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            if receive_buffer is not None:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._stream = sock.makefile("rb")
            try:
                _upgrade(sock, self._stream, host, port)
            except BaseException:
                self._stream.close()
                raise
        except BaseException:
            sock.close()
            raise
        self._sock = sock

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._sock is None:
            return
        sock, self._sock = self._sock, None
        with sock, self._stream:
            try:
                # Best effort even if the viewer has deliberately stopped draining the socket.
                sock.setblocking(False)
                sock.sendall(b"\x88\x80" + secrets.token_bytes(4))
            except OSError:
                pass

    def request(self):
        if self._sock is None:
            raise EOFError("Viewer closed")
        mask = secrets.token_bytes(4)
        self._sock.sendall(b"\x81\x84" + mask + bytes(a ^ b for a, b in zip(b"NEXT", mask)))

    def _read(self, size):
        if self._sock is None:
            raise EOFError("Viewer closed")
        data = self._stream.read(size)
        if len(data) != size:
            raise EOFError("Truncated WebSocket reply")
        return data

    def receive(self):
        # This bench endpoint sends one unmasked, final frame per reply.
        kind, size = self._read(2)
        if kind == 0x88:
            raise EOFError("Server closed preview")
        if kind not in (0x81, 0x82) or size > 127:
            raise ValueError("Unexpected WebSocket framing")
        if size == 126:
            size, = struct.unpack("!H", self._read(2))
        elif size == 127:
            size, = struct.unpack("!Q", self._read(8))
        if size > MAX_MESSAGE:
            raise ValueError("Oversized WebSocket reply")
        if kind == 0x82:
            return _metadata(self._read(size))
        if size <= 9:
            status = self._read(size)
            if status in STATUS:
                return status.decode("ascii")
        raise ValueError("Unexpected preview status")

    def next(self):
        self.request()
        return self.receive()
