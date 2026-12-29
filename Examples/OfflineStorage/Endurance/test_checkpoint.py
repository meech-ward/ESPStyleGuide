"""An in-progress capture can establish a prefix, never a completed disconnect."""
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import ble
from checkpoint import checkpoint, drained, through
from test_ble import BOOT, read
from test_trial import fixture


class Checkpoint(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = folder = Path(tmp.name)
        fixture(folder)
        sender = folder / "01.txt"
        self.panel = folder / "panel.txt"
        self.console = folder / "console.txt"
        self.db = folder / "backup.db"
        self.inputs = sender, folder / "server.txt", self.db, self.panel, self.console
        with closing(sqlite3.connect(self.db)) as db, (folder / "readings.csv").open() as csvfile:
            db.execute("create table readings(boot text, sequence int, time_ms int, ppm int, temp_mc int, rh_milli int)")
            rows = csv.reader(csvfile)
            next(rows)
            db.executemany("insert into readings values (?,?,?,?,?,?)", rows)
            db.commit()
        # Leave more samples on the receiver and a newer one still in flight.
        lines = sender.read_text().splitlines()
        end = next(n for n, row in enumerate(lines) if row.startswith("ROOM seq=158 "))
        self.rows = [row.replace("WIFI lease", "WIFI ip=192.168.0.2") for row in lines[:end+1]]
        sender.write_text("\n".join(self.rows) + "\nSTO")
        commands = self.console.read_text().splitlines()
        self.console.write_text("\n".join(commands[:6]) + "\nCOMM")
        prefix = self.panel.read_text().splitlines()[:160]
        self.panel.write_text("\n".join(prefix) + "\nDISPL")

    def test_check_during_sampling(self):
        before = {p: p.read_bytes() for p in self.inputs}
        result = checkpoint(*self.inputs)
        self.assertEqual(result["scope"], "partial")
        self.assertEqual(result["latest_seen"], 158)
        self.assertEqual(result["verified_through"], 157)
        self.assertEqual(result["last_live"], 157)
        self.assertEqual(result["reads"], 1)
        self.assertEqual(result["effects"], {"stored": 157, "repeat": 1})
        self.assertEqual(result["trailing_lines"], dict(monitor=1, console=3))
        self.assertEqual(result["partial_line_bytes"], dict(monitor=3, panel=5, console=4))
        self.assertEqual(before, {p: p.read_bytes() for p in self.inputs})
        self.assertNotIn("192.168.", str(result))

    def test_reject_altered_observations(self):
        for path in (self.panel, self.console):
            data = path.read_text()
            path.write_text(data.replace("ppm=500", "ppm=501", 1))
            with self.subTest(name=path.name), self.assertRaises(ValueError):
                checkpoint(*self.inputs)
            path.write_text(data)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("delete from readings where sequence=147")
            db.commit()
        with self.assertRaises(ValueError):
            checkpoint(*self.inputs)

    def test_boundary_and_disconnect(self):
        with self.assertRaisesRegex(ValueError, "restarted"):
            drained(self.rows + [self.rows[0]])
        with self.assertRaisesRegex(ValueError, "no complete status"):
            drained(self.rows[:4])
        with self.assertRaisesRegex(ValueError, "no complete BLE"):
            through(read(3, 5), 4)
        with self.assertRaisesRegex(ValueError, "final disconnect"):
            ble.compare(self.rows, read(10, 10), BOOT)
        with self.assertRaisesRegex(ValueError, "final disconnect"):
            ble.compare(self.rows, read(10, 10), BOOT, 12, in_progress=True)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            ble.compare(self.rows, read(10, 10)[:-1], BOOT, in_progress=True)


if __name__ == "__main__":
    unittest.main()
