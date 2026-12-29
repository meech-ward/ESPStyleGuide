"""Damage the saved USB streams independently of the archive's byte checks."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest

from replay import HERE, TrialError, incomplete, replay, timing, window

ERRORS = TrialError, SystemExit, ValueError
RUN = (HERE / "run2.txt").read_text()


class RepeatedHold(unittest.TestCase):
    def test_completed(self):
        with redirect_stdout(StringIO()) as out:
            peer, durations = replay(RUN)
        self.assertEqual(peer, "9a2bbe40")
        self.assertEqual(durations, [30317, 30289, 30289, 30379, 30304, 30304])
        self.assertIn("accepted 1806, rejected 12", out.getvalue())
        self.assertIn("min 19116, median 24142.5, max 44214", out.getvalue())
        self.assertIn("Nonzero writes 1800, ATT min/median/max us 19116/24142/44214", out.getvalue())
        self.assertIn("readiness pairs 167, elapsed 184451 ms", out.getvalue())

    def test_session_boundaries(self):
        lines = RUN.splitlines()
        for key in ("HELLO", "HOLD", "WRITE seq=1 ", "att=128", "READ percent=0", "CONNECTED ", "END PASS",
                    "LIGHT BLE connected", "LIGHT BLE left", "TEST PASS", "LIGHT local", "WIFI READY"):
            i = next(i for i, line in enumerate(lines) if key in line and int(line.split()[0]) >= 1250)
            failed = lines[i].split()[0] + " S3 END FAIL"
            for replacement in ([], [lines[i], lines[i]], [failed]):
                with self.subTest(key=key, change=replacement), self.assertRaises(ERRORS):
                    replay("\n".join(lines[:i] + replacement + lines[i+1:]))

    def test_no_early_start_or_reset(self):
        for old, new in [("1850 >S3 HELLO", "750 >S3 HELLO"), ("sdk=v6.1.1", "sdk=v6.1.0"),
                         ("2004 C6 LIGHT BLE", "2004 C6 WIFLIGHT BLE"), ("HOLD 9a2bbe40", "HOLD 00000000"),
                         ("disconnects=5", "disconnects=0"), ("cutoffs=0", "cutoffs=1"),
                         ("expiries=0", "expiries=1"), ("184449 C6 LIGHT local peer=9a2bbe40",
                                                       "184449 C6 LIGHT local peer=00000001")]:
            self.assertIn(old, RUN)
            with self.subTest(old=old), self.assertRaises(ERRORS):
                replay(RUN.replace(old, new, 1))
        with self.assertRaises(ERRORS):
            replay(RUN.replace("1850 >S3 HELLO", "1850 >S3 JOIN"))

    def test_interrupted(self):
        text = (HERE / "failure.txt").read_text()
        report = (HERE / "failure.err").read_text()
        with redirect_stdout(StringIO()) as out:
            incomplete(text, report)
        self.assertIn("INCOMPLETE", out.getvalue())
        with self.assertRaises(ERRORS):
            replay(text)
        for old, new in [("WIFLIGHT", "LIGHT"), ("END PASS", "END FAIL"), ("att=128", "att=0"),
                         ("session=1", "session=9")]:
            with self.subTest(old=old), self.assertRaises(ERRORS):
                incomplete(text.replace(old, new, 1), report)

    def test_post_join_observations(self):
        raw = (HERE / "timing.json").read_text()
        report = (HERE / "window.txt").read_text()
        with redirect_stdout(StringIO()):
            peer, durations = replay(RUN)
            good = timing(raw, durations)
        window(report, peer, good)
        for key, value in [("edges", 10), ("ble_writes", 1805), ("expired_zero", 1), ("gap_at", 1),
                           ("lit_tick_us", 150000), ("last_on_us", 31000000)]:
            with self.subTest(key=key), self.assertRaises(ERRORS):
                timing(json.dumps(good | {key: value}), durations)
        for old, new in [(peer, "deadbeef"), ('"drops":6', '"drops":5'), ("120208", "120209")]:
            with self.subTest(old=old), self.assertRaises(ERRORS):
                window(report.replace(old, new, 1), peer, good)


if __name__ == "__main__":
    unittest.main()
