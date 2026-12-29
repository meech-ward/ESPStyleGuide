"""Replay archived pair.py captures, then damage copies in memory."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import pair

from replay_pair import check, timing


ARCHIVE = Path(__file__).resolve().parent.parent / "results" / "link"
IMAGES = json.loads((ARCHIVE / "images.json").read_text())


def capture(name):
    return (ARCHIVE / f"{name}.txt").read_text(encoding="ascii")


class PairReplay(unittest.TestCase):
    def test_archived_runs(self):
        self.assertEqual(check(capture("fixed"), "short", 1, IMAGES), (20, 20, 20))
        self.assertEqual(check(capture("steady"), "steady", 8, IMAGES), (160, 160, 160))
        self.assertEqual(check(capture("restart"), "restart", 4, IMAGES), (67, 64, 64))
        self.assertEqual(check(capture("wrong"), "wrong", 2, IMAGES), (40, 40, 40))
        with self.assertRaisesRegex(ValueError, "run=389871094 seq=1 "):
            check(capture("incomplete"), "steady", 12, IMAGES)

    def test_timing_and_missing_status(self):
        self.assertIn("median_us=22552.5 p95_us=32027", timing(capture("steady"), "steady"))
        self.assertIn("from_reset_us=17666476 from_ready_us=8523744", timing(capture("restart"), "restart"))
        restored = json.loads((ARCHIVE / "restore-images.json").read_text())
        self.assertEqual(check(capture("restore"), "steady", 12, restored), (240, 240, 240))
        self.assertEqual(check(capture("restore-restart"), "restart", 4, restored), (67, 65, 65))
        with self.assertRaisesRegex(ValueError, "Expected station LINK matched"):
            check(capture("missing-status"), "steady", 12, restored)

    def test_stop_live_on_capture_gap(self):
        # Replay just the incoming serial events through the live runner.
        ap, station = Mock(), Mock()
        for name, failure in [("incomplete", "reply sequence"), ("missing-status", "stack sample")]:
            ap.reset.reset_mock()
            station.reset.reset_mock()
            rows = [row.split(" ", 2)[2] for row in capture(name).splitlines() if " station " in row]
            incoming = [(station, row) for row in rows if row.startswith(("UDP ", "LINK matched="))]
            with self.subTest(name=name), patch.object(pair, "wait_ready"), patch.object(pair, "record"), \
                    patch.object(pair, "events", side_effect=[incoming]):
                with self.assertRaisesRegex(RuntimeError, failure):
                    pair.exercise(ap, station, "steady", 12)
                self.assertEqual(ap.reset.call_count, 2)
                self.assertEqual(station.reset.call_count, 2)

    def test_missing_duplicate_and_unexpected_reset(self):
        rows = capture("fixed").splitlines(keepends=True)
        for i, row in enumerate(rows):
            with self.subTest(row=row):
                reboot = f"{row.split()[0]} station RESET\n"
                for replacement in ("", row * 2, row + reboot):
                    altered = "".join(rows[:i] + [replacement] + rows[i + 1:])
                    self.assertRaises(ValueError, check, altered, "short", 1, IMAGES)

    def test_usb_reordering_and_lost_echo(self):
        # The station can report its reply before the AP console drains.
        log = capture("fixed").replace("5160352 ap UDP ECHO run=2620159739 seq=1\n", "")
        late = "5170429 ap UDP ECHO run=2620159739 seq=1\n"
        self.assertEqual(check(log.replace("5287898 ap", late + "5287898 ap"),
                               "short", 1, IMAGES), (20, 20, 20))
        # A timeout can occur even when the AP sent an echo.
        echo = "28000000 ap UDP ECHO run=933875551 seq=2\n"
        log = capture("restart").replace("28669293 station", echo + "28669293 station")
        self.assertEqual(check(log, "restart", 4, IMAGES), (67, 65, 64))

    def test_contradictions(self):
        cases = [
            ("fixed", "short", 1, [
                ("197493 station RESET", "1 station RESET"),
                ("max_dbm=5", "max_dbm=6"), ("elf=7adc", "elf=0adc"),
                ("seq=3 state=ok", "seq=4 state=ok"),
                ("ECHO run=2620159739 seq=3", "ECHO run=2 seq=3"),
                ("elapsed_us=152831", "elapsed_us=750000"),
                ("ignored=0", "ignored=1"), ("error=0", "error=5"),
                ("lost=0", "lost=1"), ("LINK matched=20", "LINK matched=19"),
            ]),
            ("restart", "restart", 4, [
                ("elapsed_us=755317", "elapsed_us=749999"),
                ("errors=13", "errors=12"), ("error=118", "error=0"),
                ("18328194 ap TEST rejoin", "18000000 ap TEST rejoin"),
                ("LINK up=0 ms=14664", "LINK up=0 ms=10"),
                ("TEST rejoin", "TEST join"),
            ]),
            ("wrong", "wrong", 2, [
                ("10305715 station RESET", "10000000 station RESET"),
                ("TEST wrong", "TEST wrong\n2286438 station LINK up=1 ms=1"),
                ("TEST retry", "TEST join"),
            ]),
        ]
        for name, case, rounds, changes in cases:
            log = capture(name)
            for before, after in changes:
                with self.subTest(before=before):
                    self.assertIn(before, log)
                    self.assertRaises(ValueError, check, log.replace(before, after, 1), case, rounds, IMAGES)
        self.assertRaises(ValueError, check, capture("fixed")[:-1], "short", 1, IMAGES)
        self.assertRaises(ValueError, check, capture("steady"), "short", 8, IMAGES)
        self.assertRaises(ValueError, check, capture("fixed"), "steady", 2, IMAGES)
        self.assertRaises(ValueError, check, capture("restart"), "steady", 4, IMAGES)


if __name__ == "__main__":
    unittest.main()
