"""Check both C++ roles against each other and independent loopback peers."""
from contextlib import contextmanager, redirect_stdout
import errno
from io import StringIO
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import unittest

from replay import CHUNK, SIZE, check
import run


ID = 12345
START, CHECKPOINT, DATA, ACK = range(1, 5)


def header(kind, value, ident=ID):
    return struct.pack("!III", kind, ident, value)


@contextmanager
def endpoint(role, port):
    args = [run.BINARY, role, "loopback", str(port), str(ID), "clean"]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as peer:
        try:
            yield peer
        finally:
            if peer.poll() is None:
                peer.kill()


class Resume(unittest.TestCase):
    def test_transfer(self):
        for case in ("clean", "loss"):
            capture = StringIO()
            with redirect_stdout(capture):
                result = run.exchange([], [], case, "loopback")
            print(case, result)
            rows = capture.getvalue().splitlines(keepends=True)
            for index in range(len(rows)):
                with self.subTest(case=case, dropped=index), self.assertRaises(ValueError):
                    check("".join(rows[:index] + rows[index + 1:]), case)
            with self.assertRaises(ValueError):
                check(capture.getvalue().replace(f"case={case}", "case=outage", 1), "outage")

    def rejected(self, peer, error=errno.EPROTO):
        output, _ = peer.communicate(timeout=4)
        self.assertEqual(peer.returncode, 1, output)
        self.assertTrue(output.endswith(f" error={error}\n"), output)
        return output

    def test_receiver_rejects_bad_input(self):
        for frame, error in (
            (header(START, SIZE, ID + 1), errno.EPROTO),
            (header(START, SIZE - 1), errno.EPROTO),
            (header(DATA, CHUNK), errno.EPROTO),
            (header(DATA, 0, ID + 1), errno.EPROTO),
            (header(DATA, 0) + bytes(CHUNK), errno.EBADMSG),
        ):
            with self.subTest(frame=frame[:12]), endpoint("listen", 0) as peer:
                ready = peer.stdout.readline()
                port = int(re.fullmatch(rf"RX READY id={ID} port=(\d+)\n", ready)[1])
                with socket.create_connection(("127.0.0.1", port), timeout=4) as sock:
                    if frame[:4] == struct.pack("!I", DATA):
                        sock.sendall(header(START, SIZE))
                        self.assertEqual(sock.recv(12, socket.MSG_WAITALL), header(CHECKPOINT, 0))
                    sock.sendall(frame)
                    self.assertNotIn("RX COMMIT", self.rejected(peer, error))

    def test_receiver_requires_same_id_after_progress(self):
        with endpoint("listen", 0) as peer:
            ready = peer.stdout.readline()
            port = int(re.fullmatch(rf"RX READY id={ID} port=(\d+)\n", ready)[1])
            with socket.create_connection(("127.0.0.1", port), timeout=4) as sock:
                sock.sendall(header(START, SIZE))
                self.assertEqual(sock.recv(12, socket.MSG_WAITALL), header(CHECKPOINT, 0))
                key = ID.to_bytes(4, "little")
                payload = bytes(key[i % 4] ^ (i >> 8) ^ (i & 255) for i in range(CHUNK))
                sock.sendall(header(DATA, 0) + payload)
                self.assertEqual(sock.recv(12, socket.MSG_WAITALL), header(ACK, CHUNK))
            with socket.create_connection(("127.0.0.1", port), timeout=4) as sock:
                sock.sendall(header(START, SIZE, ID + 1))
                output = self.rejected(peer)
                self.assertEqual(output.count("RX COMMIT"), 1)
                self.assertEqual(output.count("RX OPEN"), 1)

    def test_sender_rejects_bad_resume(self):
        # Confirm one chunk, disconnect with a second outstanding, then change
        # the identity or advertise an older, misaligned or unsent checkpoint.
        for reply in (header(CHECKPOINT, CHUNK, ID + 1), header(CHECKPOINT, 0),
                      header(CHECKPOINT, CHUNK + 1), header(CHECKPOINT, 3 * CHUNK)):
            with self.subTest(reply=reply), socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                listener.settimeout(5)
                with endpoint("send", listener.getsockname()[1]) as peer:
                    with listener.accept()[0] as sock, sock.makefile("rb") as stream:
                        sock.settimeout(4)
                        self.assertEqual(stream.read(12), header(START, SIZE))
                        sock.sendall(header(CHECKPOINT, 0))
                        for offset in (0, CHUNK):
                            self.assertEqual(stream.read(12), header(DATA, offset))
                            self.assertEqual(len(stream.read(CHUNK)), CHUNK)
                            if offset == 0:
                                sock.sendall(header(ACK, CHUNK))
                    with listener.accept()[0] as sock:
                        sock.settimeout(4)
                        self.assertEqual(sock.recv(12, socket.MSG_WAITALL), header(START, SIZE))
                        sock.sendall(reply)
                        self.assertEqual(self.rejected(peer).count("TX OPEN"), 1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].startswith(".build/"):
        run.BINARY = Path(sys.argv.pop(1)).resolve()
    unittest.main()
