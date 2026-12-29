"""Offline WebSocket checks with synthetic headers only. No camera or network needed."""

import io
import socket
import struct
import unittest
from unittest.mock import patch

from viewer import Viewer

# RFC 6455 sample key and acknowledgement. Coalesce the first frame with the reply.
UPGRADE = (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
           b"Connection: keep-alive, Upgrade\r\n"
           b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n")
SOF = bytes.fromhex("ffd8 ffe0 0004 0000 ffc0 000b 08 00f0 0140 01 011100")
END = b"\xff\xd9"
META = struct.pack("!II", 0x01020304, 0xfedcba98)


def message(payload):
    count = len(payload)
    if count < 126:
        return bytes([0x82, count]) + payload
    if count <= 65535:
        return b"\x82\x7e" + struct.pack("!H", count) + payload
    return b"\x82\x7f" + struct.pack("!Q", count) + payload


class Chunks(io.RawIOBase):
    """Limit each underlying read, including reads inside an extended length field."""

    def __init__(self, data):
        self.input = io.BytesIO(data)

    def readable(self):
        return True

    def readinto(self, buf):
        return self.input.readinto(memoryview(buf)[:3])


class TestViewer(unittest.TestCase):
    def connect(self, data=UPGRADE, *, chunked=False):
        client, server = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        if chunked:
            stream = io.BufferedReader(Chunks(data))
            factory = patch.object(socket.socket, "makefile", return_value=stream)
            factory.start()
            self.addCleanup(factory.stop)
        else:
            server.sendall(data)
        with patch("viewer.socket.create_connection", return_value=client), \
                patch("viewer.secrets.token_bytes", return_value=b"the sample nonce"):
            peer = Viewer("local", timeout=1, receive_buffer=2048)
        self.addCleanup(peer.close)
        server.settimeout(1)
        client.settimeout(.1)
        return peer, server

    def test_request_status_and_close(self):
        peer, server = self.connect(UPGRADE + b"\x81\x04BUSY\x81\x09NO_MEMORY\x81\x04WAIT")
        with peer:
            peer.request()
            peer.request()
            self.assertEqual(peer.receive(), "BUSY")
            self.assertEqual(peer.receive(), "NO_MEMORY")
            self.assertEqual(peer.next(), "WAIT")
        peer.close()
        with self.assertRaises(EOFError):
            peer.next()

        with server.makefile("rb") as stream:
            request, frames = stream.read().split(b"\r\n\r\n")
        self.assertTrue(request.startswith(b"GET /preview HTTP/1.1\r\nHost: local:8131\r\n"))
        self.assertIn(b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", request)
        for _ in range(3):
            self.assertEqual(frames[:2], b"\x81\x84")
            self.assertEqual(bytes(a ^ b for a, b in zip(frames[2:6], frames[6:10])), b"NEXT")
            frames = frames[10:]
        self.assertEqual((len(frames), frames[:2]), (6, b"\x88\x80"))

    def test_split_headers_payload_and_size_boundaries(self):
        sizes = [len(SOF) + 2, 117, 118, 65527, 65528, 65536]
        frames = b"".join(message(META + SOF.ljust(length - 2, b"\x00") + END) for length in sizes)
        peer, _ = self.connect(UPGRADE + frames, chunked=True)
        for length in sizes:
            self.assertEqual(peer.next(), {"seq": 0x01020304, "age_ms": 0xfedcba98, "bytes": length})

    def test_bad_size_markers_and_headers(self):
        bad = [SOF, SOF[2:] + END, SOF.replace(b"\x01\x40", b"\x01\x41") + END,
               SOF.replace(b"\x00\xf0", b"\x00\xef") + END,
               SOF.replace(b"\x00\x04", b"\x00\x00") + END,
               SOF.replace(b"\xff\xc0", b"\xff\xda") + END]
        for index, jpeg in enumerate(bad):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.connect(UPGRADE + message(META + jpeg))[0].next()

    def test_invalid_frames(self):
        for data in (b"\x81\x03BAD", b"\x02\x00", b"\x82\x80", b"\xc2\x00",
                     b"\x82\x7f" + struct.pack("!Q", 65545)):
            with self.subTest(frame=data), self.assertRaises(ValueError):
                self.connect(UPGRADE + data)[0].next()

    def test_eof_and_timeout(self):
        for data in (b"", b"\x88\x00", b"\x82\x7e\x00", b"\x82\x7f", b"\x82\x20" + META):
            peer, server = self.connect(UPGRADE + data)
            server.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                peer.next()
        peer, _ = self.connect()
        with self.assertRaises(socket.timeout):
            peer.next()

    def test_refused_upgrade_releases_socket(self):
        for reply in (UPGRADE.replace(b"101", b"503"), UPGRADE.replace(b"s3p", b"000"),
                      UPGRADE.replace(b"Upgrade: websocket", b"Upgrade: other")):
            client, server = socket.socketpair()
            with client, server, patch("viewer.socket.create_connection", return_value=client):
                server.sendall(reply)
                with self.assertRaises(ValueError):
                    Viewer("local")
                self.assertEqual(client.fileno(), -1)


if __name__ == "__main__":
    unittest.main()
