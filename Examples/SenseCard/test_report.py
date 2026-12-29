"""Synthetic console checks only. No device or saved measurement required."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from report import analyze


ELF = "d4" * 32


def capture(empty=False, start=7):
    lines = [f"CARD sdk=v6.1.1 chip=esp32s3 flash=8388608 psram=8388608 elf={ELF}"]
    fields = "fault=init code=263" if empty else "sectors=61000000 sector_bytes=512 clock_khz=20000"
    for i in range(3):
        lines.append(f"CARD n={start + i} {fields} us={100 + i} heap=376000 stack={3900 - 4 * i}")
        lines.append("END FAIL" if empty else "END PASS")
    return ("\n".join(lines) + "\n").encode()


class SenseCard(unittest.TestCase):
    def test_card(self):
        raw = capture()
        result = analyze(raw, ELF, "card")
        self.assertEqual(result["sha256"], sha256(raw).hexdigest())
        self.assertEqual(result["first_n"], 7)
        self.assertEqual(result["geometry"], dict(sectors=61_000_000, sector_bytes=512,
                                                 bytes=31_232_000_000, clock_khz=20_000))
        self.assertEqual(result["elapsed_us"], dict(min=100, median=101, max=102))
        self.assertEqual(result["heap_bytes"]["median"], 376000)
        self.assertEqual(result["stack_bytes"]["min"], 3892)
        self.assertEqual(analyze(capture(start=1), ELF, "card")["first_n"], 1)

    def test_empty(self):
        result = analyze(capture(True), ELF, "empty")
        self.assertIsNone(result["geometry"])
        self.assertEqual(result["init_timeouts"], 3)
        for changed in (b"clock code=263", b"init code=0", b"init code=257", b"init code=9999",
                        b"release code=263", b"unknown code=263"):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                analyze(capture(True).replace(b"init code=263", changed, 1), ELF, "empty")

    def test_wrong_trial(self):
        for log, elf, setup in [(capture(), ELF, "empty"), (capture(True), ELF, "card"),
                                (capture(), "0" * 64, "card"), (capture(), ELF, "auto")]:
            with self.subTest(setup=setup), self.assertRaises(ValueError):
                analyze(log, elf, setup)

    def test_corruption(self):
        for old, new in [(b"v6.1.1", b"v6.1.0"), (b"esp32s3", b"esp32c6"),
                         (b"flash=8388608", b"flash=16777216"), (b"psram=8388608", b"psram=0"),
                         (b"n=7 ", b"n=0 "), (b"n=8 ", b"n=1 "), (b"n=8 ", b"n=9 "),
                         (b"61000000", b"62000000"), (b"512", b"1024"), (b"20000", b"10000"),
                         (b"us=101", b"us=-1"), (b"heap=376000", b"heap=0"),
                         (b"stack=3896", b"stack=3904"), (b"stack=3900", b"stack=6145"),
                         (b"END PASS", b"END FAIL"), (b"END PASS", b"rst:0x15"),
                         (b"END PASS", b"unknown"), (b"END PASS", b"END PASS\r")]:
            self.assertIn(old, capture())
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                analyze(capture().replace(old, new, 1), ELF, "card")

    def test_boundaries(self):
        raw = capture()
        for bad in (raw[:-1], raw.split(b"\n", 1)[1], raw + raw, raw + b"\n",
                    raw + b"Guru Meditation Error\n", raw + b"\xff\n", capture(start=2**32 - 2),
                    raw.replace(b"20000", b"20001"), raw.replace(b"61000000", b"2147483648")):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                analyze(bad, ELF, "card")

    def test_replay_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "capture.txt"
            report = Path(folder) / "expected.json"
            log.write_bytes(capture())
            report.write_text(json.dumps(analyze(log.read_bytes(), ELF, "card")))
            command = [sys.executable, "-B", Path(__file__).with_name("report.py"), log,
                       "--elf", ELF, "--expect", "card", "--check", report]
            subprocess.run(command, check=True, capture_output=True)
            log.write_bytes(capture().replace(b"\n", b"\r\n"))
            changed = subprocess.run(command, capture_output=True)
            self.assertNotEqual(changed.returncode, 0)
            self.assertIn(b"digest changed", changed.stderr)


if __name__ == "__main__":
    unittest.main()
