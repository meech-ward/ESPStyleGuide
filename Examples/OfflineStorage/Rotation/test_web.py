"""Exercise the Pi observer offline with a simulated clock and a loopback C6."""
import argparse
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import MagicMock, patch

import web

BOOT = "a123456789abcdef"
STATE = dict(boot=BOOT, sequence=42, uptime_ms=201000, age_ms=1200, revision=3)


class Clock:
    us = 0

    def sleep(self, seconds):
        self.us += round(seconds * 1_000_000)


class Observer(unittest.TestCase):
    def test_schedule_and_input(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "first"
            self.assertIsNone(web.read_schedule(path))
            path.write_text("37\n")
            self.assertEqual(web.read_schedule(path), 37)
            path.write_text("0")
            with self.assertRaises(argparse.ArgumentTypeError):
                web.read_schedule(path)
        self.assertEqual(web.source("172.20.0.5"), "172.20.0.5")
        for address in ("", "localhost", "127.0.0.1", "172.32.0.5", "169.254.1.1", "255.255.255.255"):
            with self.assertRaises(argparse.ArgumentTypeError):
                web.source(address)

    def test_allowlisted_fields(self):
        self.assertEqual(web.decode(json.dumps(dict(STATE, extra="discard"))), web.Sample(**STATE))
        empty = web.decode(json.dumps(dict(STATE, sequence=0, age_ms=None)))
        self.assertEqual(empty, (BOOT, 0, 201000, 0, 3))
        for change in (dict(age_ms=None), dict(age_ms=202000), dict(sequence=True), dict(revision=0),
                       dict(boot="0" * 16), dict(boot="unwanted,data"), dict(uptime_ms=1.1)):
            with self.assertRaises(ValueError):
                web.decode(json.dumps(dict(STATE, **change)))

    def test_bursts_stay_centered_on_rotations_and_controls(self):
        # The period varies around the estimate. A fixed time per sector drifts.
        acquisitions = [0]
        for seq in range(1, 160):
            acquisitions.append(acquisitions[-1] + (4630 if seq % 3 else 4900))
        seq = start = 0
        fast = []
        while seq < 155:
            end = start + 6_000
            now = (start + end) // 2000
            if now >= acquisitions[seq + 1]:
                seq += 1
            sample = web.Sample(BOOT, seq, now, now - acquisitions[seq], 1)
            due = web.next_poll(start, end, sample, 13)
            self.assertGreaterEqual(due, end)
            if due - start <= 20_000:
                fast.append(start / 1000)
            start = due
        for target in (13, 16, 76, 79, 139, 142):
            center = acquisitions[target]
            window = [t - center for t in fast if abs(t - center) < 1200]
            self.assertGreater(len(window), 70)
            self.assertLess(min(window), -650)
            self.assertGreater(max(window), 850)
            fast = [t for t in fast if abs(t - center) >= 1200]
        self.assertEqual(fast, [])
        self.assertEqual(web.next_poll(0, 6_000, sample, None), 1_000_000)
        stale = web.Sample(BOOT, 12, 99000, 15000, 1)
        self.assertEqual(web.next_poll(0, 6_000, stale, 13), 1_000_000)

    def test_rotations_can_be_announced_after_startup(self):
        clock = Clock()
        client = MagicMock()
        log = StringIO()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "first"

            def reply():
                if clock.us == 0:
                    raise TimeoutError("discard")
                if clock.us == 2_000_000:
                    path.write_text("43")
                body = json.dumps(dict(STATE, age_ms=clock.us // 1000 - 1000)).encode()
                response = MagicMock(status=200, length=len(body))
                response.read.return_value = body
                with_response = MagicMock()
                with_response.__enter__.return_value = response
                return with_response

            client.getresponse.side_effect = reply
            with patch.object(web, "now_us", lambda: clock.us), patch.object(web, "time", clock):
                web.capture(client, 6, log, schedule=path)
        starts = [int(line.split(",")[0]) for line in log.getvalue().splitlines()]
        self.assertEqual(starts[:5], [0, 1_000_000, 2_000_000, 3_000_000, 4_000_000])
        self.assertIn(4_840_000, starts)
        self.assertIn(5_740_000, starts)
        self.assertEqual(clock.us, 6_000_000)
        client.close.assert_called_once_with()

    def test_loopback(self):
        clock = Clock()
        calls = []
        outputs = [STATE, dict(STATE, sequence=43), None, dict(STATE, sequence=44),
                   dict(STATE, boot="b" * 16)]
        log = StringIO()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.path, self.connection))
                snapshot = outputs.pop(0)
                body = json.dumps(snapshot or {"detail": "discard"}).encode()
                self.send_response(200 if snapshot else 503)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                clock.us += 7500
                self.wfile.write(body)

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever, args=(.01,))
            worker.start()
            try:
                with closing(HTTPConnection(*server.server_address, timeout=2)) as client, \
                        patch.object(web, "now_us", lambda: clock.us), patch.object(web, "time", clock):
                    with self.assertRaisesRegex(SystemExit, "restarted"):
                        web.capture(client, 8, log)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual([path for path, _ in calls], ["/api"] * 5)
        self.assertIs(calls[0][1], calls[1][1])
        self.assertIsNot(calls[2][1], calls[3][1])
        self.assertEqual(log.getvalue().splitlines(), [
            f"0,7500,{BOOT},42,201000,1200,3",
            f"1000000,1007500,{BOOT},43,201000,1200,3",
            "2000000,2007500,0000000000000000,0,0,0,0",
            f"3007500,3015000,{BOOT},44,201000,1200,3",
            f"4007500,4015000,{'b' * 16},42,201000,1200,3",
        ])


if __name__ == "__main__":
    unittest.main()
