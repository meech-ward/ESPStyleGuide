"""Host-only parser and accounting checks. No SDK or board required."""
import io
import socket
import threading
import unittest
from unittest.mock import patch
from pathlib import Path

from replay import check_cancellations, check_handoff, check_slow
from verify import TONE, WebSocket, check_jpeg, reconcile, record


class TestStream(unittest.TestCase):
    def test_fragmented_and_coalesced(self):
        def send(peer):
            with peer:
                peer.sendall(b"A 0 ")
                peer.sendall(b"789 640\n" + TONE[:10])
                peer.sendall(TONE[10:] + b"END blocks=1\n")

        client, server = socket.socketpair()
        writer = threading.Thread(target=send, args=(server,))
        writer.start()
        with client, client.makefile("rb") as stream:
            client.settimeout(2)
            self.assertEqual(record(stream), ("A", 0, 789, 640))
            self.assertEqual(record(stream), {"blocks": 1})
        writer.join()

    def test_reject_bad_framing_or_payload(self):
        for data in (b"", b"V 0 1 65537\n", b"A 0 1 640\n" + TONE[:-1],
                     b"A 0 1 640\n" + bytes(640), b"END blocks=2"):
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                record(io.BytesIO(data))

    def test_qvga_marker(self):
        # Header fixture only, deliberately no encoded image data.
        marker = bytes.fromhex("ffd8 ffe0 0004 0000 ffc0 000b 08 00f0 0140 01 011100 ffd9")
        check_jpeg(marker)
        for bad in (marker[:-1], marker.replace(b"\x01\x40", b"\x01\x41"),
                    marker.replace(b"\x00\x04", b"\x00\x00")):
            with self.assertRaises(ValueError):
                check_jpeg(bad)

    def test_websocket_short_and_extended_frames(self):
        # The handshake nonce and reply are the public RFC 6455 example.
        upgrade = (b"HTTP/1.1 101 Switching Protocols\r\n"
                   b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n")
        messages = b"\x82\x0aA 0 0 640\n" + b"\x82\x7e\x02\x80" + TONE + b"\x88\x00"
        client, peer = socket.socketpair()
        with client, peer, patch("verify.secrets.token_bytes", side_effect=lambda n: b"the sample nonce"[:n]):
            stream = WebSocket("local", client, io.BytesIO(upgrade + messages))
            self.assertEqual(record(stream), ("A", 0, 0, len(TONE)))
            self.assertEqual(stream.read(125), b"")
            short = WebSocket("local", client, io.BytesIO(upgrade + messages[:-3]))
            with self.assertRaises(ValueError):
                record(short)

    def test_slow_reader_rejects_failure_and_stalled_completion(self):
        traces = Path(__file__).parent / "results" / "diagnostics"
        with self.assertRaisesRegex(ValueError, "failed or incomplete"):
            check_slow((traces / "loop8-slow-1.txt").read_text(), 1)
        with self.assertRaisesRegex(ValueError, "send exceeded"):
            check_slow((traces / "loop8-slow-2.txt").read_text(), 1)

    def test_handoff_rejects_leaked_buffer_and_wrong_transport(self):
        trace = (Path(__file__).parent / "results" / "loop-handoff.txt").read_text()
        with self.assertRaisesRegex(ValueError, "leaked frame"):
            check_handoff(trace.replace("returned=6", "returned=5", 1))
        with self.assertRaisesRegex(ValueError, "unexpected restart"):
            check_handoff(trace.replace("transport=tcp case=BOTH", "transport=ws case=BOTH", 1))

    def test_warmup_termination_and_partial_accounting(self):
        trace = ("LOOP transport=ws case=WARM\n"
                 "STREAM cancelled acquired=0 returned=0 blocks=9 camera=0 mic=0 dma=0 warmup=2 "
                 "replaced=0 dropped=5 video=0 audio=0 v_pending=0 a_pending=4 "
                 "v_failed=0 a_failed=0 slots=3 join_us=35000\n"
                 "SINK cancelled video=0 audio=0 before_us=290000 close_us=38000\n"
                 "LOOP END PASS\n")
        self.assertEqual(check_cancellations(trace), [38000])
        for old, new in (("returned=0", "returned=1"), ("v_failed=0", "v_failed=1"),
                         ("dropped=5", "dropped=4"), ("slots=3", "slots=2"), ("dma=0", "dma=1"),
                         ("warmup=2", "warmup=4"), ("WARM", "EARLY"), ("PASS", "FAIL"),
                         ("close_us=38000", "close_us=80"), ("SINK cancelled video=0", "SINK cancelled video=1")):
            with self.subTest(change=new), self.assertRaises(ValueError):
                check_cancellations(trace.replace(old, new))

    def test_count_internal_and_trailing_gaps(self):
        self.assertEqual(reconcile([0, 1, 4, 7], 10, 4, 6), 2)
        self.assertEqual(reconcile(range(4), 100, 4, 96), 96)
        for seq, total, sent, lost in (([0, 0], 3, 2, 1), ([0, 2], 2, 2, 0),
                                      ([0, 1], 3, 2, 0), ([0], 3, 2, 2)):
            with self.assertRaises(ValueError):
                reconcile(seq, total, sent, lost)


if __name__ == "__main__":
    unittest.main()
