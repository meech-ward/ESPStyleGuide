"""Inject one change at a time without touching the archived recordings."""
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from replay import replay

ROOT = Path(__file__).resolve().parent


class ReplayTests(unittest.TestCase):
    def reject(self, name, pattern, replacement):
        path = ROOT / f"results-{name}.txt"
        original = path.read_text()
        changed = re.sub(pattern, replacement, original, count=1, flags=re.MULTILINE)
        self.assertNotEqual(changed, original)
        read_text = Path.read_text

        def read(source):
            return changed if source == path else read_text(source)

        with patch.object(Path, "read_text", read), self.assertRaises(RuntimeError):
            replay(ROOT)

    def test_queue(self):
        for pattern, replacement in [
            (r"^(HISTORY .*\n)(TIMING .*\n)", r"\2\1"),
            (r"^SAMPLE .*\n", ""),
            (r"^(SAMPLE .*\n)", r"\1\1"),
            (r"^SAMPLE boot=\w+", "SAMPLE boot=aaaaaaaaaaaaaaaa"),
            (r"'error': '0'", "'error': '263'"),
            (r"max_ack_interval_ms=655\.53", "max_ack_interval_ms=9000.00"),
            (r"checked=19", "checked=20"),
        ]:
            with self.subTest(pattern=pattern):
                self.reject("queue", pattern, replacement)

    def test_retry(self):
        for pattern, replacement in [
            (r"^(END run=2 .*?'boot': ')\w+", r"\1aaaaaaaaaaaaaaaa"),
            (r"^END run=1 .*\n", ""),
            (r"^COMMANDS .*\n", ""),
            (r"^COMMANDS", "Traceback (most recent call last):\nCOMMANDS"),
            (r"expiry_ms=\d+", "expiry_ms=900"),
            (r"^RETRY .*\n", ""),
        ]:
            with self.subTest(pattern=pattern):
                self.reject("burst-retry", pattern, replacement)

    def test_board_captures(self):
        self.reject("c6", "stored=15 gaps=45", "stored=16 gaps=45")
        self.reject("c6", "EMPTY error=263", "EMPTY error=0")
        self.reject("plus", "'generation': '64'", "'generation': '1'")
        self.reject("plus", "'min_heap': '254944'", "'min_heap': '200000'")
        self.reject("current", "age_ms=1130", "age_ms=1")
        self.reject("current", ", 'capacity': '6'", "")
        self.reject("current", "elf=\\w+", "elf=" + "f" * 64)
        self.reject("current", "ppm=509", "ppm=0")
        self.reject("current", "7, 8, 9, 10, 11, 12, 13", "8, 9, 10, 11, 12, 13, 14")
        self.reject("serialization", "pin_after=1", "pin_after=0")
        self.reject("serialization", "closed=1", "closed=0")
        self.reject("serialization", r"snapshot_ms=329\.72", "snapshot_ms=1.00")

    def test_unexpected_loss(self):
        self.reject("followup-loss", "112, 113", "112, 114")
        self.reject("followup-loss", "stored=94 gaps=2", "stored=96 gaps=0")
        self.reject("followup-loss", r"pause_ms=0", "pause_ms=1000")
        self.reject("followup-loss", r"max_read_ms=700\.53", "max_read_ms=7.00")
        self.reject("followup-loss", "RuntimeError: unexpected loss", "PASS")

    def test_followup_burst(self):
        self.reject("followup-burst", "pause_ms=1000", "pause_ms=0")
        self.reject("followup-burst", "stored=24 gaps=0", "stored=22 gaps=2")

    def test_followup(self):
        self.reject("followup", "^# c6\n", "")
        self.reject("followup", r"expiry_ms=\d+", "expiry_ms=900")
        self.reject("followup", "stored=96 gaps=0", "stored=94 gaps=2")
        self.reject("followup", "seq=168 ppm=507", "seq=167 ppm=507")
        self.reject("followup", r"^MISSING .*\n", "")
        self.reject("followup", "PASS\\n\\Z", "RuntimeError: unexpected loss\n")


if __name__ == "__main__":
    unittest.main()
