"""Check the isolated server using a local socket pair, without any network service."""
from contextlib import closing
import socket
import struct

from peer import Connection, packet, require, upgrade, wait_for_drop


def masked(code, payload):
    key = b"1234"
    size = len(payload)
    length = bytes([128 | size]) if size < 126 else b"\xfe" + struct.pack("!H", size)
    return bytes([128 | code]) + length + key + bytes(c ^ key[i % 4] for i, c in enumerate(payload))


def rejected(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("accepted an invalid reply")


def check():
    local, remote = socket.socketpair()
    with closing(local), closing(remote):
        remote.settimeout(1)
        remote.sendall(b"GET /bench HTTP/1.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
        response = upgrade(local)
        require(response.startswith(b"HTTP/1.1 101 ") and
                response.endswith(b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n"),
                "unexpected upgrade")
        client = Connection(local)
        body = b"x" * 128
        remote.sendall(masked(9, b"ok") + masked(1, body) + masked(1, b"done"))
        client.expect(body.decode())
        require(remote.recv(4, socket.MSG_WAITALL) == b"\x8a\x02ok", "missing pong")
        client.expect("done")
        client.frame(1, b"A", final=False)
        client.frame(0, b"B")
        require(remote.recv(6, socket.MSG_WAITALL) == b"\x01\x01A\x80\x01B", "fragment encoding")
        require(packet(1, body) == b"\x81\x7e\x00\x80" + body, "extended size")
        remote.sendall(masked(8, b"\x03\xe8"))
        remote.shutdown(socket.SHUT_WR)
        client.close()
        require(remote.recv(4, socket.MSG_WAITALL) == b"\x88\x02\x03\xe8", "close encoding")

    for invalid in (packet(1, b"unmasked"), masked(2, b"binary"),
                    masked(1, b"y" * 129), masked(9, b"z" * 126)):
        local, remote = socket.socketpair()
        with closing(local), closing(remote):
            remote.sendall(invalid)
            rejected(Connection(local).text)
    # The old socket can still appear open even after a replacement arrives.
    listener, offered = socket.socketpair()
    active, old = socket.socketpair()
    with listener, offered, active, old:
        offered.sendall(b"pending")
        require(wait_for_drop(listener, Connection(active), 1) == "replacement", "missed replacement")
        listener.recv(7)
        old.shutdown(socket.SHUT_WR)
        require(wait_for_drop(listener, Connection(active), 1) == "closed", "missed EOF")
    print("SocketClient peer checks passed. Upgrade, masking, control frames, payload limits.")


if __name__ == "__main__":
    check()
