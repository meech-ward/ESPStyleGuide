"""Use synthetic readings, a disposable public CA and private local files only."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from subprocess import check_output
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "RoomMonitor/Archive"))
import archive
from coverage import coverage
import identity

HEADER = b"destination,boot,sequence,time_ms,ppm,temp_mc,rh_milli\n"


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        path = Path(folder.name) / "tls"
        identity.make(path)
        cls.pem = (path / "ca.pem").read_bytes()
        cls.ca_hash = sha256(cls.pem).hexdigest()
        cls.target = sha256(f"telemetry.test/{cls.ca_hash}".encode()).hexdigest()[:16]

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.ca = root / "old.pem"
        self.ca.write_bytes(self.pem)
        self.csv = root / "pending.csv"
        self.out = root / "archive ?.sqlite"

    def row(self, n, boot="0000000000000007", ms=0):
        return f"{self.target},{boot},{n},{ms},65535,-45000,100000\n".encode()

    def preserve(self, raw):
        self.csv.write_bytes(raw)
        return archive.preserve(self.csv, self.ca, self.out)

    def test_full_cli(self):
        raw = HEADER + b"".join(self.row(i, ms=i * 5000) for i in range(1, 3970))
        self.csv.write_bytes(raw)
        self.ca.write_bytes(self.pem.replace(b"\n", b"\r\n"))
        output = check_output([sys.executable, "-B", HERE / "archive.py", self.csv,
                               "--ca", self.ca, "--out", self.out])
        digest = sha256(raw).hexdigest()
        self.assertIn(f"3969 pending readings, CSV sha256={digest}".encode(), output)
        self.assertEqual(self.csv.read_bytes(), raw)
        self.assertEqual(self.out.stat().st_mode & 0o077, 0)
        with closing(sqlite3.connect(self.out)) as db:
            self.assertEqual(db.execute("SELECT * FROM source").fetchall(), [(digest, self.ca_hash)])
            entries = db.execute("SELECT * FROM pending ORDER BY position").fetchall()
            self.assertEqual(entries, [(i, self.target, "0000000000000007", i, i * 5000, 65535,
                                        -45000, 100000) for i in range(1, 3970)])

        summary = json.loads(check_output([sys.executable, "-B", HERE / "coverage.py", self.csv, self.out,
                                           "--expect", "3969", "--ca", self.ca]))
        self.assertEqual(summary, dict(verified=3969, first_sequence=1, last_sequence=3969,
                                       span_ms=3968 * 5000, intervals=3968, min_ms=5000,
                                       median_ms=5000, mean_ms=5000, max_ms=5000))

    def test_timing_from_nonzero_sequence(self):
        raw = HEADER + b"".join(self.row(i, ms=t) for i, t in enumerate([27, 30, 32, 43], 41))
        self.preserve(raw)
        original = self.out.read_bytes()
        self.assertEqual(coverage(self.csv, self.out, 4),
                         dict(verified=4, first_sequence=41, last_sequence=44, span_ms=16,
                              intervals=3, min_ms=2, median_ms=3, mean_ms=5.33, max_ms=11))
        self.assertEqual(self.out.read_bytes(), original)
        self.ca.write_bytes(self.pem.rstrip(b"\n"))
        with self.assertRaisesRegex(ValueError, "original public CA"):
            coverage(self.csv, self.out, 4, self.ca)

    def test_single_boot_only_for_coverage(self):
        for second, error in [(self.row(1, "f" * 16, 5), "one boot"), (self.row(3, ms=5), "gap"),
                              (self.row(2), "increasing")]:
            self.preserve(HEADER + self.row(1) + second)
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                coverage(self.csv, self.out, 2)
            self.out.unlink()
        self.preserve(HEADER + self.row(1) + self.row(2, ms=5))
        with self.assertRaisesRegex(ValueError, "queue depth"):
            coverage(self.csv, self.out, 3)

    def test_changed_archive(self):
        for sql, error in [
                ("ALTER TABLE pending ADD COLUMN extra INTEGER", "schema"),
                ("UPDATE pending SET position=3 WHERE position=2", "position"),
                ("UPDATE pending SET temp_mc=1 WHERE position=2", "differs"),
                ("DELETE FROM pending WHERE position=2", "differs"),
                ("UPDATE source SET csv_sha256=ca_sha256", "digest"),
                ("UPDATE source SET ca_sha256=csv_sha256", "Wrong receiver"),
                ("INSERT INTO source SELECT * FROM source", "metadata")]:
            self.preserve(HEADER + self.row(1) + self.row(2, ms=5))
            with closing(sqlite3.connect(self.out)) as db, db:
                db.execute(sql)
            with self.subTest(sql=sql), self.assertRaisesRegex(ValueError, error):
                coverage(self.csv, self.out, 2)
            self.out.unlink()

    def test_gaps_reset_and_limits(self):
        raw = HEADER + self.row(42) + self.row(2**32 - 1, ms=2**63 - 1) + self.row(1, "f" * 16)
        self.assertEqual(self.preserve(raw)[0], 3)
        with closing(sqlite3.connect(self.out)) as db:
            self.assertEqual(db.execute("SELECT sequence FROM pending ORDER BY position").fetchall(),
                             [(42,), (2**32 - 1,), (1,)])

    def test_bad_export(self):
        first = self.row(1, ms=5)
        second = self.row(2, ms=9)
        bad_rows = [first, self.row(2, ms=4), self.row(0), self.row(2**32), self.row(2, ms=2**63),
                    self.row(2, "0" * 16), self.row(2, "A" * 16), self.row(2, "7"),
                    second.replace(self.target.encode(), b"0" * 16),
                    second.replace(b"65535", b"65536"), second.replace(b"65535", b"-1"),
                    second.replace(b"-45000", b"-45001"), second.replace(b"-45000", b"130001"),
                    second.replace(b"100000", b"100001"), second.replace(b"100000", b"-1"),
                    second.replace(b",2,", b",02,"), second.replace(b",9,", b",+9,"), second[:-1],
                    second.replace(b"\n", b"\r\n"), second + b"\n", b"\xff"]
        for i, row in enumerate(bad_rows):
            with self.subTest(case=i), self.assertRaises(ValueError):
                self.preserve(HEADER + first + row)
            self.assertFalse(self.out.exists())
        for raw in (b"", HEADER, first, HEADER + second + first, HEADER + second + self.row(1, "f" * 16) + second,
                    HEADER + b"".join(map(self.row, range(1, 3971)))):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                self.preserve(raw)
            self.assertFalse(self.out.exists())

    def test_wrong_ca_and_existing_output(self):
        self.ca.write_bytes(self.pem.rstrip(b"\n"))  # Same certificate with different PEM bytes.
        with self.assertRaisesRegex(ValueError, "Wrong receiver"):
            self.preserve(HEADER + self.row(1))
        self.assertFalse(self.out.exists())
        self.ca.write_bytes(self.pem + self.pem)
        with self.assertRaises(ValueError):
            self.preserve(HEADER + self.row(1))
        self.assertFalse(self.out.exists())
        self.ca.write_bytes(self.pem)
        self.out.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            self.preserve(HEADER + self.row(1))
        self.assertEqual(self.out.read_bytes(), b"original")

    def test_reopen_before_publication(self):
        original = archive.verify

        def damaged(path, raw, source):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE pending SET ppm=1 WHERE position=2")
            original(path, raw, source)

        with patch.object(archive, "verify", damaged), self.assertRaisesRegex(ValueError, "differs"):
            self.preserve(HEADER + self.row(1) + self.row(2))
        self.assertFalse(self.out.exists())

        def raced(path, raw, source):
            original(path, raw, source)
            self.out.write_bytes(b"unexpected")

        with patch.object(archive, "verify", raced), self.assertRaises(FileExistsError):
            self.preserve(HEADER + self.row(1))
        self.assertEqual(self.out.read_bytes(), b"unexpected")

    def test_interrupted_import(self):
        with patch.object(archive, "verify", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.preserve(HEADER + self.row(1))
        self.assertEqual(set(self.out.parent.iterdir()), {self.ca, self.csv})


if __name__ == "__main__":
    unittest.main()
