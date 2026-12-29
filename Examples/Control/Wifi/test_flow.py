"""Simulate each old-socket outcome and exercise the live and replay paths."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from flow import replay, trial
from test_sensor_trial import BOOT, Sender


class Link(Sender):
    def __init__(self, outcome, failures):
        super().__init__()
        self.socket = Mock()
        self.outcome = outcome
        self.failures = failures
        self.probing = False
        self.attempts = 0
        self.active = False
        self.acks = []

    def __enter__(self):
        self.attempts += 1
        if 1 < self.attempts <= self.failures + 1:
            raise ConnectionRefusedError()
        self.active = True
        return super().__enter__()

    def __exit__(self, *_):
        self.active = self.probing = False

    def ask(self, command):
        if self.probing:
            if command != "PROGRESS":
                raise AssertionError(command)
            if isinstance(self.outcome, Exception):
                raise self.outcome
            if self.outcome:
                return self.outcome
        return super().ask(command)

    def expect(self, command, expected):
        if command.startswith("ACK "):
            if self.generation == 1:
                raise AssertionError("Premature ACK on old socket")
            self.acks.append(int(command.split()[1]))
        super().expect(command, expected)


def capture(link, previous=False, count=6):
    if previous:
        link.first, link.count, link.offered = 1, 12, 12
    log = StringIO()
    clock = 0

    def advance(seconds):
        nonlocal clock
        clock += seconds
        if seconds == 1.5:
            if not link.active or not log.getvalue().endswith("DROP NOW\n") or link.queue != [link.first]:
                raise AssertionError("First row must be waiting on an open connection")
            link.probing = True
            link.offer()  # model a new measurement before the receiver reconnects

    with TemporaryDirectory() as folder, redirect_stdout(log):
        with patch("flow.Client", return_value=link), patch("flow.latest", link.latest):
            with patch("flow.sleep", advance), patch("flow.monotonic", lambda: clock):
                trial("unpublished-host", Path(folder) / "trial.sqlite", count, BOOT)
    return log.getvalue()


class FlowTest(unittest.TestCase):
    def test_outcomes(self):
        for failure, reason in [(TimeoutError(), "timeout"), (ConnectionResetError(), "socket"),
                                (RuntimeError("bad response b''"), "eof"), ("STALE", "stale")]:
            with self.subTest(reason=reason):
                link = Link(failure, 2)
                text = capture(link)
                link.socket.settimeout.assert_called_once_with(1.5)
                self.assertFalse(link.active)
                self.assertEqual(link.acks, [1, 2, 3, 4, 5, 6])
                self.assertIn(f"PROBE result={reason} elapsed_ms=1500", text)
                self.assertIn("CONNECT attempt=3 delay_ms=1000 ready", text)
                self.assertNotIn("unpublished-host", text)
                replay("FLASH verified elf=" + "b" * 64 + "\n" + text, BOOT)

    def test_completed_previous_batch(self):
        text = capture(Link("STALE", 0), previous=True, count=2)
        self.assertIn("first=13 stored=2 missing=[]", text)
        replay(text)

    def test_fail_closed(self):
        for outcome, faults, failure in [(None, 0, TimeoutError), ("INVALID", 0, RuntimeError),
                                         (TimeoutError(), 4, TimeoutError),
                                         (RuntimeError("bad response b'wrong'"), 0, RuntimeError)]:
            with self.subTest(outcome=outcome):
                link = Link(outcome, faults)
                with self.assertRaises(failure):
                    capture(link)
                self.assertEqual(link.acks, [])
                self.assertFalse(link.active)
                self.assertEqual(link.attempts, 1 + faults)

    def test_corruption(self):
        text = capture(Link(TimeoutError(), 1))
        with self.assertRaisesRegex(RuntimeError, "Unexpected boot"):
            replay(text, "f" * 16)
        for old, new in [
            ("source=scd4x", "source=generated"),
            ("EMPTY error=0", "EMPTY error=263"),
            ("DROP NOW\n", ""),
            ("result=timeout", "result=ok"),
            ("elapsed_ms=1500", "elapsed_ms=0"),
            ("attempt=1", "attempt=2"),
            ("delay_ms=500", "delay_ms=250"),
            ("generation=2", "generation=1"),
            (f"boot={BOOT} source=scd4x generation=2", "boot=" + "1" * 16 + " source=scd4x generation=2"),
            ("offered=2 pending=2", "offered=2 pending=1"),
            ("time_ms=5000", "time_ms=5001"),
            ("result=duplicate", "result=inserted"),
            ("ppm=502", "ppm=510"),
            ("ACK seq=2 REMOVED\n", ""),
            ("ACK seq=6 REMOVED", "ACK seq=6 MISMATCH"),
            ("offered=6 pending=0", "offered=6 pending=1"),
            ("stored=6", "stored=5"),
            ("sha256=", "sha256=0"),
            ("PASS", "PASS\nRebooting..."),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(RuntimeError):
                    replay(text.replace(old, new, 1))


if __name__ == "__main__":
    unittest.main()
