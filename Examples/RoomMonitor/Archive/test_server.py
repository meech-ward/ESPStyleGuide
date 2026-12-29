"""Use a real TLS socket, disk-backed database and throwaway identities."""
from contextlib import closing, contextmanager, redirect_stdout
from io import StringIO
from itertools import combinations
from pathlib import Path
import sqlite3
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

import client
import identity
import serve


BOOT = 0xfedcba9876543210
SAMPLE = 5000, 850, -1234, 65000


@contextmanager
def running(keys, db, **options):
    with serve.Server(("127.0.0.1", 0), keys, db, **options) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


class Archive(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        directory = Path(scratch.name)
        self.keys = directory / "keys"
        self.db = directory / "test.db"
        identity.make(self.keys)
        self.ca = self.keys / "ca.pem"

    def rows(self):
        with closing(sqlite3.connect(self.db)) as connection:
            return connection.execute("""
                SELECT boot,sequence,time_ms,ppm,temp_mc,rh_milli
                FROM readings ORDER BY rowid
                """).fetchall()

    def test_sync_before_every_write(self):
        # Force the less durable setting on each fresh connection. Observe
        # the effective value at the schema, insert and repeat paths.
        observed = []
        connect = sqlite3.connect

        class Connection(sqlite3.Connection):
            def execute(self, sql, *args):
                if sql.lstrip().startswith(("CREATE", "INSERT")):
                    observed.append(super().execute("PRAGMA synchronous").fetchone()[0])
                return super().execute(sql, *args)

        def opened(*args, **kwargs):
            conn = connect(*args, factory=Connection, **kwargs)
            conn.execute("PRAGMA synchronous=OFF")
            return conn

        with patch.object(serve.sqlite3, "connect", opened), running(self.keys, self.db) as port:
            for _ in range(2):
                client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
        self.assertEqual(observed, [3, 3, 3])

    def test_unavailable_sync_cannot_release_reading(self):
        with running(self.keys, self.db) as port, \
                patch.object(serve, "configure", side_effect=sqlite3.OperationalError("unsupported")):
            with self.assertRaisesRegex(ValueError, "503"):
                client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
            self.assertEqual(self.rows(), [])

    def test_lost_reply_and_restart(self):
        first = ("fedcba9876543210", 1, *SAMPLE)
        with running(self.keys, self.db, lose_first_ack=True) as port:
            with self.assertRaises(OSError):
                client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
            self.assertEqual(self.rows(), [first])
            client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
            self.assertEqual(self.rows(), [first])

        with running(self.keys, self.db) as port:
            def put(boot, sequence, *reading):
                client.put("127.0.0.1", port, self.ca, boot, sequence, *reading)

            put(BOOT, 1, *SAMPLE)
            for index in range(len(SAMPLE)):
                edited = list(SAMPLE)
                edited[index] += 1
                with self.assertRaisesRegex(ValueError, "409"):
                    put(BOOT, 1, *edited)
            self.assertEqual(self.rows(), [first])
            put(1, 1, *SAMPLE)
            put(BOOT, 4294967295, 2**63 - 1, 65535, 130000, 100000)
            self.assertEqual(self.rows(), [
                first, ("0000000000000001", 1, *SAMPLE),
                ("fedcba9876543210", 4294967295, 2**63 - 1, 65535, 130000, 100000),
            ])

    def test_slow_start(self):
        committed = []
        with patch.object(serve, "sleep", lambda delay: committed.append((delay, self.rows()))), \
                running(self.keys, self.db, slow_start=True) as port:
            for seq in (12, 12, 13):
                client.put("127.0.0.1", port, self.ca, BOOT, seq, *SAMPLE)
        self.assertEqual(committed, [(4, [("fedcba9876543210", 12, *SAMPLE)])] * 2)
        self.assertEqual(len(self.rows()), 2)

    def test_pause_once_after_commit(self):
        committed = []
        with patch.object(serve, "sleep", lambda delay: committed.append((delay, self.rows()))), \
                running(self.keys, self.db, pause_at=3) as port:
            for boot, seq in [(BOOT, 2), (BOOT, 3), (BOOT, 3), (1, 3)]:
                client.put("127.0.0.1", port, self.ca, boot, seq, *SAMPLE)
        self.assertEqual(committed, [(4, self.rows()[:2])])
        self.assertEqual(len(self.rows()), 3)

    def test_busy_start(self):
        log = StringIO()
        keys = [(BOOT, 1), (BOOT, 12), (1, 12)]
        with patch.object(serve, "sleep") as pause, redirect_stdout(log), \
                running(self.keys, self.db, busy_start=True) as port:
            def put(boot, seq, sample=SAMPLE):
                client.put("127.0.0.1", port, self.ca, boot, seq, *sample)

            with self.assertRaisesRegex(ValueError, "400"):
                put(BOOT, 1, (0, 0, 0, 100001))
            for boot, seq in keys:
                with self.assertRaisesRegex(ValueError, "503"):
                    put(boot, seq)
            self.assertEqual(self.rows(), [])
            self.assertEqual(log.getvalue().splitlines(), [
                f"ARCHIVE boot={boot:016x} seq={seq} effect=busy" for boot, seq in keys
            ])
            for boot, seq in keys:
                put(boot, seq)
            put(BOOT, 12)
            put(BOOT, 13)
            self.assertEqual([c.args for c in pause.call_args_list], [(2.2,)] * 7)
        self.assertEqual(self.rows(), [(f"{boot:016x}", seq, *SAMPLE) for boot, seq in keys + [(BOOT, 13)]])

    def test_refuse_first_valid_put_before_commit(self):
        log = StringIO()
        with redirect_stdout(log), running(self.keys, self.db, refuse_first=True) as port:
            def put(seq, sample=SAMPLE):
                client.put("127.0.0.1", port, self.ca, BOOT, seq, *sample)

            with self.assertRaisesRegex(ValueError, "HTTP 400"):
                put(13, (0, 0, 0, 100001))
            with self.assertRaisesRegex(ValueError, "HTTP 500"):
                put(13)
            self.assertEqual(self.rows(), [])
            self.assertEqual(log.getvalue().splitlines(), ["ARCHIVE injected_http=500"])
            put(13)
            put(13)
            put(14)
        self.assertEqual(self.rows(), [(f"{BOOT:016x}", seq, *SAMPLE) for seq in (13, 14)])
        self.assertEqual(log.getvalue().splitlines()[1:], [
            f"ARCHIVE boot={BOOT:016x} seq=13 effect=stored",
            f"ARCHIVE boot={BOOT:016x} seq=13 effect=repeat",
            f"ARCHIVE boot={BOOT:016x} seq=14 effect=stored",
        ])

    def test_exclusive_trials(self):
        modes = dict(lose_first_ack=True, slow_start=True, pause_at=3, busy_start=True, refuse_first=True)
        for pair in combinations(modes.items(), 2):
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, "at most one trial"):
                with running(self.keys, self.db, **dict(pair)):
                    self.fail("combined trials started")

    def test_refusal_and_recovery(self):
        other = self.keys.parent / "other"
        identity.make(other)
        with running(self.keys, self.db) as port:
            with self.assertRaises(ssl.SSLCertVerificationError):
                client.put("127.0.0.1", port, other / "ca.pem", BOOT, 1, *SAMPLE)
            self.assertEqual(self.rows(), [])

            with closing(sqlite3.connect(self.db)) as blocker:
                blocker.execute("BEGIN IMMEDIATE")
                with self.assertRaisesRegex(ValueError, "503"):
                    client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
                self.assertEqual(self.rows(), [])
            client.put("127.0.0.1", port, self.ca, BOOT, 1, *SAMPLE)
            self.assertEqual(self.rows(), [("fedcba9876543210", 1, *SAMPLE)])

    def test_wire_bounds(self):
        route = "/samples/fedcba9876543210/1"
        payload = b"5000 850 -1234 65000\n"
        self.assertEqual(serve.decode(route, payload), ("fedcba9876543210", 1, *SAMPLE))
        for invalid in ["/samples/0000000000000000/1", "/samples/f/1", route + "?",
                        route[:-1] + "0", route[:-1] + "01", route[:-1] + "4294967296"]:
            with self.assertRaises(ValueError):
                serve.decode(invalid, payload)
        for invalid in [payload[:-1], payload + b" ", b"0  0 0 0\n", b"0 0 -0 0\n",
                        b"0 0 0\n", b"5000 65536 0 0\n", b"5000 0 130001 0\n",
                        b"0 0 -45001 0\n", b"0 0 0 100001\n", b"0 0 0 -1\n",
                        b"-1 0 0 0\n", b"9223372036854775808 0 0 0\n"]:
            with self.assertRaises(ValueError):
                serve.decode(route, invalid)
        with running(self.keys, self.db) as port:
            with self.assertRaisesRegex(ValueError, "400"):
                client.put("127.0.0.1", port, self.ca, BOOT, 1, 0, 0, 0, 100001)
            self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
