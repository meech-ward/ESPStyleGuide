"""Synthetic MBIN fields only. No SDK, device or actual radio configuration."""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bcf import inspect


def field(kind, data=b""):
    return struct.pack("<HH", kind, len(data)) + data


MAGIC = field(0x8000, b"MMBC")
BOARD = field(0x8100, b"CA!!")
US = field(0x8101, b"US\0\0data")
AU = field(0x8101, b"AU\0\0data")
DESC = field(0x8102, b"CA\0\0text")
END = field(0x8F00)
BCF = MAGIC + BOARD + US + AU + DESC + END
APP = b"prefix CA" + BCF + b"suffix CA"


class Profile(unittest.TestCase):
    def test_only_region_tags_count(self):
        self.assertEqual(inspect(APP, BCF), ("US", "AU"))

    def test_embedded_identity(self):
        for app in (b"", APP * 2, APP.replace(b"data", b"diff"), APP + BCF.replace(b"US", b"CA")):
            self.assertRaises(ValueError, inspect, app, BCF)

    def test_truncation(self):
        for size in range(len(BCF)):
            self.assertRaises(ValueError, inspect, APP, BCF[:size])

    def test_invalid_fields(self):
        for data in (
            BCF.replace(b"MMBC", b"MMFW"), BCF + b"\0", BCF[:-4] + field(0x8F00, b"tail"),
            MAGIC + US + BOARD + END, MAGIC + BOARD + DESC + END,
            BCF.replace(AU, US), BCF.replace(AU, BOARD), BCF.replace(AU, field(0x8101, b"AU\0\0")),
            BCF.replace(AU, field(0x8101, b"AU\0\0x")), BCF.replace(AU, field(0x8101, b"AU12data")),
            BCF.replace(b"US", b"us"), BCF.replace(US, struct.pack("<HH", 0x8101, 65532)),
        ):
            with self.subTest(data=data):
                self.assertRaises(ValueError, inspect, data, data)

    def test_exact_requirement_and_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "app.bin"
            bcf = Path(directory) / "board.mbin"
            app.write_bytes(APP)
            bcf.write_bytes(BCF)
            cmd = [sys.executable, "-B", Path(__file__).with_name("bcf.py"), app, bcf]
            for code, status in [([], 0), (["--require", "US"], 0), (["--require", "CA"], 1)]:
                run = subprocess.run(cmd + code, capture_output=True, text=True)
                self.assertEqual(run.returncode, status, run.stderr)
                self.assertIn("Embedded regions US AU", run.stdout)
                for blob in (APP, BCF):
                    self.assertIn(hashlib.sha256(blob).hexdigest(), run.stdout)
                if status:
                    self.assertIn("Missing regulatory section for CA", run.stderr)


if __name__ == "__main__":
    unittest.main()
