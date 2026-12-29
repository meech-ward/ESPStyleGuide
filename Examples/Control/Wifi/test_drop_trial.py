"""Run the receiver and replay against an in-process sender and temporary SQLite."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from drop_trial import replay, trial
from test_sensor_trial import BOOT, Sender


def capture(offered=2):
    sender = Sender()
    sender.first, sender.count, sender.offered = 1, 12, 12
    log = StringIO()

    def advance(seconds):
        if seconds == 12:
            if not log.getvalue().endswith("DROP NOW\n") or sender.queue != [13]:
                raise AssertionError("Expected a pending first reading at the USB trigger")
            for _ in range(offered):
                sender.offer()

    with TemporaryDirectory() as directory, redirect_stdout(log):
        with patch("drop_trial.Client", return_value=sender), patch("drop_trial.latest", sender.latest):
            with patch("drop_trial.sleep", side_effect=advance):
                trial("fake-host", Path(directory) / "samples.sqlite", BOOT)
    return log.getvalue()


class DropTrial(unittest.TestCase):
    def test_reconnect(self):
        text = capture()
        self.assertIn("first=13 stored=6 missing=[]", text)
        self.assertNotIn("fake-host", text)
        replay(text)
        replay("FLASH verified elf=" + "a" * 64 + "\n" + text, BOOT)
        replay(capture(offered=1))
        with self.assertRaisesRegex(RuntimeError, "Unexpected boot"):
            replay(text, "0" * 16)
        with self.assertRaises(RuntimeError):
            capture(offered=0)

    def test_corruption(self):
        text = capture()
        for old, new in [
            ("source=scd4x", "source=generated"),
            ("pending=0", "pending=1"),
            ("DROP NOW\n", ""),
            ("generation=2", "generation=1"),
            ("offered=3 pending=3", "offered=3 pending=2"),
            ("ppm=513", "ppm=510"),
            ("ppm=515", "ppm=510"),
            ("ppm=517", "ppm=510"),
            ("age_ms=50", "age_ms=12000"),
            ("time_ms=70000", "time_ms=65000"),
            ("COMMIT seq=15", "COMMIT seq=16"),
            ("ACK seq=13 REMOVED\n", ""),
            ("offered=6 pending=0 dropped=0", "offered=6 pending=0 dropped=1"),
            ("sha256=", "sha256=0"),
            ("PASS", "PASS\nreset"),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(RuntimeError):
                    replay(text.replace(old, new, 1))
        with self.assertRaises(RuntimeError):
            replay(text.replace(f"boot={BOOT} source=scd4x generation=2", "boot=" + "1" * 16 +
                                " source=scd4x generation=2"))


if __name__ == "__main__":
    unittest.main()
