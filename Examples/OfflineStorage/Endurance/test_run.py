"""Exercise the real serial capture with twelve hours of conversions and no wall-clock waits."""
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import run
from test_report import synthetic

RESET = "rst:0x15 (USB_UART_HPSYS),boot:0x1e (SPI_FAST_FLASH_BOOT)"
ELF = "1" * 64
READY = f"WIFI READY target=esp32c6 app=room_monitor elf={ELF}"
LEASE = "WIFI ip=192.0.2.2"
JOIN = "JOIN test\tfixture-only"


class Port:
    def __init__(self, lines):
        self.lines = iter(lines)
        self.writes = []
        self.now = 0

    def reset_input_buffer(self):
        pass

    def read_until(self, *, size):
        self.line = next(self.lines, None)
        if self.line is None:
            self.now = 50_000  # Past the capture deadline.
            return b""
        return (self.line + "\r\n").encode()

    def write(self, data):
        self.writes.append((self.line, data))
        return len(data)


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as tmp:
            synthetic(Path(tmp))
            cls.expected = (Path(tmp) / "01.txt").read_text()
        # Put USB prompts, echo and addresses back into the sanitized replay.
        raw = cls.expected.replace("WIFI lease", LEASE).replace(
            "TIME OK", f"TIME READY\nTIME OK\n{READY}\n{JOIN}\n{READY}")
        cls.lines = [RESET, *raw.splitlines()]

    def capture(self, lines):
        port = Port(lines)
        self.writes = port.writes
        serial = SimpleNamespace(Serial=lambda *a, **kw: nullcontext(port))
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)), \
                patch.dict(sys.modules, serial=serial), patch.object(run.bench, "locate", return_value="fake"), \
                patch.object(run.time, "monotonic", lambda: port.now), patch.object(run.time, "sleep"), \
                patch.object(run.time, "time", return_value=1800000000):
            (Path(tmp) / "esp-bench").mkdir()
            args = SimpleNamespace(id="a" * 16, elf=ELF, receiver="192.0.2.1", ssid="test", log=Path(tmp) / "monitor")
            result = run.run(args, BytesIO(b"fixture-only\n"))
            return result, args.log.read_text()

    def test_twelve_hours(self):
        result, log = self.capture([*self.lines, RESET])
        self.assertEqual(result, dict(boot="000000000000000a", span_ms=43_200_000, released=8641, confirmed=12))
        self.assertEqual(log.replace(LEASE, "WIFI lease"), self.expected)
        self.assertEqual(self.writes[:3], [
            ("TIME READY", b"\nCLOCK 1800000000\n"), (READY, f"\n{JOIN}\n".encode()),
            ("ROOM HTTP status=0 port=80", b"\nSOURCE 192.0.2.1\n")])
        interruptions, polls = [], []
        for line, command in self.writes[3:]:
            self.assertRegex(line, r"^STORE released .* seq=\d+ depth=0 ")
            seq = int(line.split()[3][4:])
            if command == b"\nSTATUS\n":
                polls.append(seq)
            else:
                interruptions.append((seq, command))
        self.assertEqual(interruptions, [(13 + 720 * h, b"\nHOLD\n" if h in (0, 6) else b"\nDROP\n")
                                         for h in range(12)])
        self.assertEqual(len(polls), 700)
        self.assertEqual(polls[:3], [1, 133, 145])
        self.assertTrue(all(b - a >= 12 for a, b in zip(polls, polls[1:])))

    def test_capture_rejects_bad_start_or_missing_evidence(self):
        first = next(i for i, row in enumerate(self.lines) if row.startswith("STORE released "))
        prefix = self.lines[:first]
        release = self.lines[first]
        for marker, replacement, reason in [
                ("ready depth=0", "ready depth=1", "empty flash"),
                ("archive=queued", "archive=full", "durable offer"),
                ("ROOM seq=1", "ROOM seq=2", "Missing conversion")]:
            with self.subTest(change=marker), self.assertRaisesRegex(SystemExit, reason):
                self.capture([row.replace(marker, replacement) for row in prefix])
        for row, reason in [(RESET, "restarted"), ("STORE error=1", "Storage failure"),
                            ("WIFI drop=ESP_OK", "Unexpected disconnect confirmation"),
                            (release.replace("000a ", "000b "), "release identity"),
                            (release.replace("seq=1 ", "seq=2 "), "release identity")]:
            with self.subTest(row=row), self.assertRaisesRegex(SystemExit, reason):
                self.capture([*prefix, row])

    def test_release_while_another_offer_is_in_flight(self):
        # The next conversion can print either its sampler or storage row
        # first. An empty release must cover the latest conversion too.
        index = next(i for i, row in enumerate(self.lines) if row.startswith("STORE released "))
        release = self.lines[index]
        sample = next(row for row in self.lines if row.startswith("ROOM seq=2 "))
        saved = next(row for row in self.lines if row.startswith("STORE saved ") and " seq=2 " in row)
        pending = saved.replace("depth=1", "depth=2"), release.replace("depth=0", "depth=1")
        for early, receipt in [(sample, release), pending]:
            with self.subTest(early=early):
                with self.assertRaisesRegex(SystemExit, "Timed out before final drain"):
                    self.capture([*self.lines[:index], early, receipt])
                self.assertEqual(len(self.writes), 3)  # Only CLOCK, JOIN and SOURCE.

    def test_missing_confirmation_or_final_drain(self):
        with self.assertRaisesRegex(SystemExit, "Missing disconnect confirmation"):
            self.capture([row for row in self.lines if row != "WIFI drop=ESP_OK"])
        with self.assertRaisesRegex(SystemExit, "Timed out before final drain"):
            self.capture(self.lines[:-1])


if __name__ == "__main__":
    unittest.main()
