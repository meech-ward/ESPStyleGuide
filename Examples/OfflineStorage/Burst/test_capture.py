from io import BytesIO, StringIO
from ipaddress import IPv4Address
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from capture import bench, record


class Capture(unittest.TestCase):
    args = SimpleNamespace(receiver=IPv4Address("192.168.50.7"), ssid="bench", elf="a"*64)
    ready = f"WIFI READY target=esp32c6 app=burst elf={args.elf}"
    rows = ["rst:0x15 (USB_UART_HPSYS),boot:0x1e", "TIME READY", "TIME OK",
            ready, "WIFI ip=192.168.50.34", "WIFI source=ok",
            "BURST boot=41760000beef1212 groups=16 size=12", "PUT seq=1", "BURST PASS"]

    def setUp(self):
        self.pipe = BytesIO()
        self.out = StringIO()

    def exercise(self, lines):
        with patch.object(bench, "usb_reset"), patch("capture.time.time", return_value=1800000000):
            record(self.pipe, lines, self.args, BytesIO(b"example-key\n"), self.out)

    def test_only_one_join_and_no_credential_in_evidence(self):
        self.exercise(self.rows)  # Minimal final marker. report.py checks all 192.
        self.assertEqual(self.out.getvalue().splitlines(), [self.ready, *self.rows[-3:]])
        self.assertEqual(self.pipe.getvalue(), b"\nCLOCK 1800000000\n\nJOIN bench\texample-key\n\nSOURCE 192.168.50.7\n")

    def test_buffered_prompts_and_repeated_requests(self):
        self.exercise([self.ready, "BURST PASS", *self.rows[:2], *self.rows[1:4], *self.rows[3:]])
        self.assertEqual(self.pipe.getvalue().count(b"JOIN "), 1)
        self.assertEqual(self.out.getvalue().splitlines(), [self.ready, *self.rows[-3:]])

    def test_refuse_wrong_image_before_provisioning(self):
        with self.assertRaises(SystemExit):
            self.exercise([*self.rows[:3], self.ready.replace("burst", "other")])
        self.assertNotIn(b"JOIN", self.pipe.getvalue())

    def test_early_restart_link_loss_and_timeout(self):
        for bad in ("rst:0x15", "WIFI disconnected reason=8", "TIME READY", self.ready, "BURST FAIL"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.exercise([*self.rows[:-1], bad, "BURST PASS"])
        with self.assertRaises(SystemExit):
            self.exercise(self.rows[:-1])


if __name__ == "__main__":
    unittest.main()
