"""Exercise both sides of the USB helper in memory, without SSH or serial hardware."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import fcntl
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acquire

TAG = sha256(b"example").hexdigest()[:16]
# Deliberately invalid FlashRing. Acquisition must preserve a stopped, damaged store.
MEDIA = bytes(range(256)) * 1024


def table():
    entries = [(1, 2, 0x9000, 0x6000, b"nvs"), (1, 1, 0xf000, 0x1000, b"phy_init"),
               (0, 0, 0x10000, 0x300000, b"factory"), (1, 2, 0x310000, 0x6000, b"room_cfg"),
               (1, 0x40, 0x320000, 0x40000, b"outbox")]
    body = b"".join(struct.pack("<HBBII16sI", 0x50aa, *entry, 0) for entry in entries)
    return (body + b"\xeb\xeb" + b"\xff" * 14 + bytes.fromhex("7c8e4926683fbcd643560c3a3aef57e1")).ljust(3072, b"\xff")


class Acquisition(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "esp-bench").mkdir()
        self.dest = self.root / "outbox.bin"
        self.link = self.root / "usb-C6"
        self.link.symlink_to("ttyACM3")
        self.devices = [SimpleNamespace(vid=0x303a, pid=0x1001, serial_number="Example",
                                        device=self.link.resolve())]
        self.rom = SimpleNamespace(CHIP_NAME="ESP32-C6", secure_download_mode=False,
                                   get_flash_encryption_enabled=lambda: False, get_secure_boot_enabled=lambda: 0)
        self.cmds = Mock(spec=["connect_esp", "run_stub", "attach_flash", "detect_flash_size", "read_flash"])
        self.cmds.connect_esp.return_value = nullcontext(self.rom)
        self.cmds.detect_flash_size.return_value = "4MB"
        self.cmds.read_flash.side_effect = [table(), MEDIA]

    def usb_host(self, command, *, input, **kwargs):
        self.assertEqual(command[0], "ssh")
        self.assertEqual(command[-2], "lab")
        length = int(re.search(r"buffer.read\((\d+)\)", command[-1])[1])
        modules = {"esptool": SimpleNamespace(cmds=self.cmds),
                   "serial.tools.list_ports": SimpleNamespace(comports=lambda: self.devices)}
        reply = io.BytesIO()
        with patch.dict(sys.modules, modules), patch.object(Path, "home", return_value=self.root), \
                patch.object(Path, "glob", return_value=[self.link]), \
                patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(input[length:]))), \
                patch("sys.stdout", SimpleNamespace(buffer=reply)):
            exec(input[:length], {"__name__": "outbox_usb"})
        self.assertEqual(reply.getvalue(), sha256(MEDIA).digest() + MEDIA)
        return SimpleNamespace(stdout=reply.getvalue())

    def test_only_outbox(self):
        manifest = json.loads((Path(__file__).resolve().parents[2] / "Comparison/results/images.json").read_bytes())
        self.assertEqual([3072, sha256(table()).hexdigest()], manifest["flash"]["images"]["0x8000"])
        with patch("subprocess.run", self.usb_host), redirect_stdout(io.StringIO()):
            acquire.acquire("lab", TAG, self.dest)
        self.assertEqual(self.dest.read_bytes(), MEDIA)
        self.assertEqual(self.dest.stat().st_mode & 0o077, 0)
        stub = self.cmds.run_stub.return_value
        self.assertEqual(self.cmds.mock_calls, [
            call.connect_esp(port=str(self.link)), call.run_stub(self.rom), call.attach_flash(stub),
            call.detect_flash_size(stub), call.read_flash(stub, 0x8000, 3072, no_progress=True),
            call.read_flash(stub, 0x320000, 262144, no_progress=True)])

    def test_requires_explicit_stop(self):
        with patch("sys.argv", ["acquire.py", "--host", "lab", "--id", TAG, str(self.dest)]), \
                patch("subprocess.run") as ssh, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            acquire.main()
        ssh.assert_not_called()

    def test_busy_board(self):
        with (self.root / "esp-bench" / (TAG + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch("subprocess.run", self.usb_host), self.assertRaisesRegex(SystemExit, "Board busy"):
                acquire.acquire("lab", TAG, self.dest)
        self.cmds.connect_esp.assert_not_called()

    def test_no_device_or_duplicate(self):
        for devices in ([], self.devices * 2):
            self.devices = devices
            with patch("subprocess.run", self.usb_host), self.assertRaisesRegex(SystemExit, "absent or ambiguous"):
                acquire.acquire("lab", TAG, self.dest)
            self.cmds.connect_esp.assert_not_called()

    def test_wrong_device(self):
        for field, value in (("CHIP_NAME", "ESP32-S3"), ("secure_download_mode", True),
                             ("get_flash_encryption_enabled", lambda: True), ("get_secure_boot_enabled", lambda: 1)):
            with patch.object(self.rom, field, value), self.assertRaises(SystemExit):
                acquire.read_outbox(self.link, self.cmds)
        self.cmds.run_stub.assert_not_called()
        self.cmds.detect_flash_size.return_value = "8MB"
        with self.assertRaisesRegex(SystemExit, "4 MB"):
            acquire.read_outbox(self.link, self.cmds)
        self.cmds.read_flash.assert_not_called()

    def test_unexpected_partition_or_partial_read(self):
        for offset in (132, 136, 140, 156):  # outbox offset, length, label, flags
            changed = bytearray(table())
            changed[offset] ^= 1
            self.cmds.read_flash.side_effect = [changed]
            with self.assertRaisesRegex(SystemExit, "partition table"):
                acquire.read_outbox(self.link, self.cmds)
        self.cmds.read_flash.side_effect = [table(), MEDIA[:-1]]
        with self.assertRaisesRegex(SystemExit, "Incomplete outbox"):
            acquire.read_outbox(self.link, self.cmds)

    def test_no_partial_output(self):
        wire = sha256(MEDIA).digest() + MEDIA
        for reply in (wire[:-1], b"x" + wire[1:], b"banner" + wire):
            with patch("subprocess.run", return_value=SimpleNamespace(stdout=reply)), self.assertRaises(SystemExit):
                acquire.acquire("lab", TAG, self.dest)
            self.assertFalse(self.dest.exists())

    def test_no_overwrite(self):
        def raced(*args, **kwargs):
            self.dest.write_bytes(b"existing")
            return SimpleNamespace(stdout=sha256(MEDIA).digest() + MEDIA)
        with patch("subprocess.run", raced), self.assertRaises(FileExistsError):
            acquire.acquire("lab", TAG, self.dest)
        with patch("subprocess.run") as ssh, self.assertRaises(SystemExit):
            acquire.acquire("lab", TAG, self.dest)
        ssh.assert_not_called()
        self.assertEqual(self.dest.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
