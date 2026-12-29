"""Exercise both receiver modes against a six-slot fake sender and real scratch SQLite."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from exercise import fields
from sensor_trial import replay, trial


BOOT = "0123456789abcdef"


class Sender:
    first = count = generation = offered = 0

    def __init__(self, outage=False):
        self.outage = outage
        self.queue = []
        self.last_snapshot = 0
        self.waiting_for_first = True
        self.cleaning_up = False

    def __enter__(self):
        self.generation += 1
        return self

    def __exit__(self, *_):
        pass

    def offer(self):
        self.offered += 1
        if len(self.queue) < 6:
            self.queue.append(self.first + self.offered - 1)

    @staticmethod
    def sample(seq):
        return f"seq={seq} ppm={500 + seq} temp_mc=21000 rh_milli=42100"

    def latest(self, _):
        if not self.count:
            return "EMPTY error=0"
        if self.outage and self.offered < self.count and self.last_snapshot == self.offered:
            self.offer()
        self.last_snapshot = self.offered
        return f"SAMPLE boot={BOOT} {self.sample(self.first + self.offered - 1)} age_ms=50 error=0"

    def ask(self, command):
        if command == "INFO":
            return (f"INFO boot={BOOT} source=scd4x generation={self.generation} heap=300000 min_heap=290000 "
                    "largest=200000 http_stack=4200 sample_stack=3600 monitor_stack=2400 fifo_bytes=272 capacity=6")
        if command == "PROGRESS":
            lost = self.offered - 6 if self.outage and self.offered > 6 else 0
            return (f"PROGRESS first={self.first} requested={self.count} offered={self.offered} "
                    f"pending={len(self.queue)} dropped={lost} running={int(self.offered < self.count)} error=0")
        if command == "READ":
            if self.waiting_for_first:
                self.waiting_for_first = False
                return "EMPTY"
            if not self.queue:
                self.offer()
            seq = self.queue[0]
            return f"ITEM {self.sample(seq)} time_ms={seq * 5000}"
        raise AssertionError(command)

    def status(self, command):
        status = fields(self.ask(command), command)
        if self.cleaning_up and self.offered == self.count:
            status["running"] = "1"
            self.cleaning_up = False
        return status

    def expect(self, command, expected):
        if command.startswith("START "):
            self.first = self.first + self.count if self.first else 1
            self.count = int(command.split()[1])
            self.offered = 0
            self.waiting_for_first = self.cleaning_up = True
        elif command == f"ACK {self.queue[0]}" and expected == "REMOVED":
            self.queue.pop(0)
        else:
            raise AssertionError(command)


def run(sender, path, count, outage=False):
    log = StringIO()
    with patch("sensor_trial.Client", return_value=sender), patch("sensor_trial.latest", sender.latest):
        with patch("sensor_trial.sleep") as wait, redirect_stdout(log):
            trial("fake-host", path, count, outage, BOOT)
            if wait.call_count < 2:
                raise AssertionError("Expected both conversion and cleanup waits")
    return log.getvalue()


class SensorTrial(unittest.TestCase):
    def test_normal_and_followup(self):
        sender = Sender()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "samples.sqlite"
            first = run(sender, path, 12)
            second = run(sender, path, 3)
        self.assertIn("first=1 stored=12 missing=[]", first)
        self.assertIn("first=13 stored=3 missing=[]", second)
        self.assertNotIn("fake-host", first)
        replay(first)
        replay(second, BOOT)
        with self.assertRaisesRegex(RuntimeError, "Unexpected initial boot"):
            replay(first, "f" * 16)

    def test_outage(self):
        with TemporaryDirectory() as directory:
            text = run(Sender(outage=True), Path(directory) / "samples.sqlite", 10, True)
        self.assertIn("first=1 stored=6 missing=[7, 8, 9, 10]", text)
        replay(text)
        for original, altered in [
            ("source=scd4x", "source=generated"),
            ("generation=2", "generation=3"),
            ("result=duplicate", "result=inserted"),
            ("ACK seq=2 REMOVED\n", ""),
            ("ppm=502", "ppm=503"),
            ("time_ms=15000", "time_ms=10000"),
            ("boot=" + BOOT, "boot=" + "1" * 16),
            ("pending=6 dropped=4", "pending=5 dropped=5"),
            ("error=0", "error=263"),
            ("missing=[7, 8, 9, 10]", "missing=[]"),
            ("sha256=", "sha256=0"),
            ("min_heap=290000", "min_heap=1000"),
            ("PASS", "PASS\nreboot"),
        ]:
            with self.subTest(original=original):
                self.assertIn(original, text)
                with self.assertRaises(RuntimeError):
                    replay(text.replace(original, altered, 1))


if __name__ == "__main__":
    unittest.main()
