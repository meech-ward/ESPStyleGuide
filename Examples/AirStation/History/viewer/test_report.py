"""Offline checks for expected sequence windows and the saved C6 receiver capture."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from report import attempts, main, open_history, render, window


def embedded(html):
    return json.loads(html.split('id="history">', 1)[1].split('</script>', 1)[0])


class ReportTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE samples (
            boot TEXT, seq INTEGER, ppm INTEGER, temp_mc INTEGER,
            rh_milli INTEGER, time_ms INTEGER, PRIMARY KEY(boot, seq))""")
        db.executemany("INSERT INTO samples VALUES(?,?,?,?,?,?)", [
            ("other", 4, 999, 1000, 5000, 4),
            ("one", 2, 510, -2600, 12020, 120),
            ("one", 3, 510, -2600, 12020, 225),
            ("one", 5, 0, None, 0, 530),
        ])

    def test_gaps_and_equal_samples(self):
        data = window(self.db, "one", 1, 7, 4)
        self.assertEqual(data["rows"], [
            None, [510, -2600, 12020, 120], [510, -2600, 12020, 225],
            None, [0, None, 0, 530], None, None])
        self.assertEqual(embedded(render(data, "generated")), dict(data, source="generated"))

    def test_empty_range_and_singleton(self):
        self.assertEqual(window(self.db, "one", 6, 3)["rows"], [None, None, None])
        self.assertEqual(window(self.db, "one", 3, 1)["rows"], [[510, -2600, 12020, 225]])

    def test_reject_invalid_bounds_and_wrong_boot(self):
        for args in [("one", 0, 1), ("one", 1, 0), ("one", 1, 10001), ("one", 3, 5, 8),
                     ("one", 3, 5, 3), ("one", 2**32, 2), ("missing", 1, 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                window(self.db, *args)

    def test_input_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "my #1.sqlite"
            with self.assertRaises(sqlite3.OperationalError):
                open_history(path)
            self.assertFalse(path.exists())
            path.touch()
            db = open_history(path)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("CREATE TABLE forbidden(value)")
            finally:
                db.close()

    def test_no_code_from_boot_token(self):
        token = "</script><script>throw Error()</script>"
        self.db.execute("UPDATE samples SET boot=? WHERE boot='other'", (token,))
        page = render(window(self.db, token, 4, 1), "unknown")
        self.assertNotIn(token, page)
        self.assertEqual(embedded(page)["boot"], token)

    def test_attempts_without_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path, output = Path(folder) / "example.sqlite", Path(folder) / "attempts.html"
            self.db.executescript("""
                CREATE TABLE attempts(id, boot, first_seq, requested, stored, offered, dropped, error);
                INSERT INTO attempts VALUES
                    (1, 'outage', 1, 4, 0, 0, 0, 263),
                    (2, 'outage', 1, 4, 0, 0, 0, 263),
                    (3, 'outage', 1, 4, 0, NULL, NULL, NULL);
            """)
            db = sqlite3.connect(path)
            self.db.backup(db)
            db.close()
            with patch("sys.argv", ["report.py", str(path), "--list"]), redirect_stdout(StringIO()) as out:
                main()
            self.assertIn("outage", out.getvalue())
            self.assertIn("2 failed · 1 unknown · 8 unproduced readings", out.getvalue())
            with patch("sys.argv", ["report.py", str(path), "--boot", "outage", "--attempts",
                                    "-o", str(output)]), redirect_stdout(StringIO()):
                main()
            page = output.read_text()
            self.assertEqual(embedded(page)["rows"], [])
            self.assertEqual([a["id"] for a in embedded(page)["attempts"]], [1, 2, 3])
            self.assertEqual(page.count("<td>Error 263</td>"), 2)
            self.assertNotIn("Every expected sample", page)
            self.assertIn("<td>Unknown</td>", page)

    def test_inconsistent_attempt_counts_rejected(self):
        self.db.executescript("""
            CREATE TABLE attempts(id, boot, first_seq, requested, stored, offered, dropped, error);
            INSERT INTO attempts VALUES (1,'one',1,8,3,3,2,263);
        """)
        with self.assertRaises(ValueError):
            attempts(self.db, "one")

    def test_simulated_host_capture(self):
        page = Path(__file__).with_name("simulated.html").read_text(encoding="utf-8")
        data = embedded(page)
        self.assertEqual(data["boot"], "3463c0b6bd6fa204")
        self.assertEqual(data["rows"], [[500 + i, 25003, 37002, ms] for i, ms in enumerate(
            (5715, 10739, 15754, 26709, 31767))])
        self.assertEqual(data["attempts"], [
            dict(id=1, first=1, requested=8, offered=3, stored=3, dropped=0, error=264),
            dict(id=2, first=4, requested=2, offered=2, stored=2, dropped=0, error=0),
        ])
        self.assertEqual(data.pop("source"), "simulated")
        self.assertEqual(render(data, "simulated"), page)

    def test_recorded_recovery(self):
        page = Path(__file__).with_name("recovery.html").read_text(encoding="utf-8")
        data = embedded(page)
        self.assertEqual((data["source"], data["first"], data["recovery"]), ("generated", 265, 325))
        rows = data["rows"]
        self.assertEqual(len(rows), 210)
        self.assertEqual([265 + i for i, row in enumerate(rows) if row is None], list(range(271, 316)))
        self.assertEqual(rows[0], [500, 25000, 42000, 77253])
        self.assertEqual(rows[-1], [504, 25000, 42000, 99303])
        source = data.pop("source")
        self.assertEqual(render(data, source), page)


if __name__ == "__main__":
    unittest.main()
