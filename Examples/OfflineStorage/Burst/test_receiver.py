"""Exercise the real TLS receiver on loopback with the C6's synthetic conversions."""
from contextlib import closing, contextmanager, redirect_stdout
from http.client import HTTPResponse, RemoteDisconnected
from io import StringIO
from pathlib import Path
import socket
import sqlite3
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

import receiver
import identity

BOOT = "fedcba9876543210"


class Burst(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.keys = self.root / "tls"
        identity.make(self.keys)
        self.context = ssl.create_default_context(cafile=str(self.keys / "ca.pem"))

    @contextmanager
    def running(self, lose_at=None):
        self.db = self.root / f"trial-{lose_at}.sqlite"
        log = StringIO()
        with redirect_stdout(log), receiver.Server(("127.0.0.1", 0), self.keys, self.db,
                                                    lose_at=lose_at) as server:
            self.address = server.server_address
            worker = Thread(target=server.serve_forever, args=(0.05,))
            worker.start()
            try:
                yield log
            finally:
                server.shutdown()
                worker.join()

    def connect(self):
        sock = socket.create_connection(self.address, timeout=4)
        return self.context.wrap_socket(sock, server_hostname="telemetry.test")

    def rows(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute("SELECT boot,sequence,time_ms,ppm,temp_mc,rh_milli "
                              "FROM readings ORDER BY sequence").fetchall()

    def put(self, sock, seq, *, keep=False, status=200, ppm=None, close=False):
        value = 400 + seq if ppm is None else ppm
        body = f"{5000 * seq} {value} 21000 42000\n".encode("ascii")
        header = (f"PUT /samples/{BOOT}/{seq} HTTP/1.1\r\nHost: telemetry.test\r\n"
                  f"Content-Type: text/plain\r\nContent-Length: {len(body)}\r\n")
        if close:
            header += "Connection: close\r\n"
        sock.sendall((header + "\r\n").encode("ascii") + body)
        with HTTPResponse(sock) as reply:
            reply.begin()
            self.assertEqual((reply.version, reply.status), (11, status))
            self.assertEqual(reply.getheader("Connection"), "keep-alive" if keep else "close")
            expected = f"ACK {BOOT} {seq}\n".encode("ascii") if status == 200 else b""
            self.assertEqual(reply.length, len(expected))
            self.assertEqual(reply.read(), expected)
        if not keep:
            self.assertEqual(sock.recv(1), b"")

    def test_192_conversions(self):
        for lose_at in (None, 15):
            with self.subTest(lose_at=lose_at), self.running(lose_at) as log:
                groups = []
                for base in range(0, 192, 48):
                    groups.extend([n] for n in range(base + 1, base + 13))
                    groups.append(range(base + 13, base + 25))
                    groups.append(range(base + 25, base + 37))
                    groups.extend([n] for n in range(base + 37, base + 49))
                if lose_at:
                    groups[12:13] = [range(13, 16), range(15, 25)]
                expected = []
                lost = False
                for session, group in enumerate(groups, 1):
                    with self.connect() as sock:
                        for index, seq in enumerate(group, 1):
                            effect = "repeat" if lost and seq == lose_at else "stored"
                            expected.append(f"SESSION id={session} index={index} boot={BOOT} seq={seq}")
                            expected.append(f"ARCHIVE boot={BOOT} seq={seq} effect={effect}")
                            if seq == lose_at and not lost:
                                with self.assertRaises(RemoteDisconnected):
                                    self.put(sock, seq)
                                self.assertEqual(self.rows()[-1], (BOOT, 15, 75000, 415, 21000, 42000))
                                expected.append("ARCHIVE no_reply_after_commit")
                                lost = True
                            else:
                                self.put(sock, seq, keep=index < len(group))
                self.assertEqual(log.getvalue().splitlines(), expected)
                self.assertEqual(self.rows(), [(BOOT, n, 5000 * n, 400 + n, 21000, 42000)
                                               for n in range(1, 193)])

    def test_count_cap_and_terminal_replies(self):
        with self.running() as log:
            with self.connect() as sock:
                for index in range(1, 13):
                    self.put(sock, 13, keep=index < 12)
            with self.connect() as sock:
                self.put(sock, 13, keep=True)
                self.put(sock, 13, ppm=900, status=409)
            with self.connect() as sock:
                self.put(sock, 14, ppm=65536, status=400)
            with self.connect() as sock:
                self.put(sock, 14, close=True)
            self.assertEqual(self.rows(), [(BOOT, 13, 65000, 413, 21000, 42000),
                                           (BOOT, 14, 70000, 414, 21000, 42000)])
            self.assertNotIn("SESSION id=3", log.getvalue())
            self.assertIn(f"SESSION id=4 index=1 boot={BOOT} seq=14", log.getvalue())


if __name__ == "__main__":
    unittest.main()
