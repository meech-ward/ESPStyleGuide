"""Keep the observer armed before the monitor can enter its first hold."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import arm_panel as arm

ELF = "ef" * 32
READY = f"WIFI READY target=esp32c6 app=air_display elf={ELF}"
BOOT = "abcd" * 4
START = f"ROOM boot={BOOT} storage=0 station=0 elf={ELF}"
ADDRESS = "192.168.10.90"
LEASE = "WIFI ip=" + ADDRESS
HTTP = "ROOM HTTP status=0 port=80"
LIVE = f"DISPLAY state=LIVE seq=1 boot={BOOT} ppm=600"


class Armed(unittest.TestCase):
    def setUp(self):
        self.port = Mock()
        self.messages = StringIO()
        self.output = redirect_stdout(self.messages)
        self.output.__enter__()
        self.addCleanup(self.output.__exit__, None, None, None)

    def join(self, lines, secret):
        with patch.object(arm.bench, "usb_reset"), patch.object(arm.bench, "serial_lines", return_value=lines):
            arm.join(self.port, ELF, "test", secret)

    def test_identity_before_join_and_status_after_lease(self):
        secret = BytesIO(b"only-for-test\n")
        with self.assertRaises(SystemExit):
            self.join([arm.RESET, READY[:-1]+"0"], secret)
        self.assertEqual(secret.tell(), 0)
        self.port.write.assert_not_called()
        self.join([arm.RESET, READY, READY, LEASE, "WIFI status=ESP_OK rssi=-50"], secret)
        self.assertEqual([c.args[0] for c in self.port.write.call_args_list],
                         [b"\nJOIN test\tonly-for-test\n", b"\nSTATUS\n"])
        self.assertEqual(self.messages.getvalue(), READY + "\n")

    def test_no_arm_on_lease_alone_or_reboot(self):
        for extra in ([], [READY], [arm.RESET], ["WIFI status=ESP_FAIL rssi=0"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.join([arm.RESET, READY, LEASE, *extra], BytesIO(b"only-for-test\n"))

    def test_wait_for_complete_address_and_one_boot(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"monitor"
            def lines():
                path.write_text(f"{START}\n{HTTP}\n{LEASE[:-1]}")
                yield "DISPLAY state=SET SOURCE"
                path.write_text(f"{START}\n{HTTP}\n{LEASE}\n")
                yield "DISPLAY state=SET SOURCE"
            with patch.object(arm.bench, "serial_lines", return_value=lines()):
                self.assertEqual(arm.wait_for_monitor(self.port, path), (arm.IPv4Address(ADDRESS), BOOT))
            with self.assertRaises(SystemExit):
                arm.wait_for_monitor(self.port, path)
        self.assertEqual(self.messages.getvalue(), "ARMED\n")
        self.assertIsNone(arm.target([START, LEASE]))
        for extra in ([START], ["WIFI disconnected reason=8"], ["WIFI ip=192.0.2.1"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arm.target([START, LEASE, HTTP, *extra])

    def test_need_live_observation_before_waiting_hours(self):
        with patch.object(arm.bench, "serial_lines", return_value=["WIFI source=ok", LIVE]), \
                patch.object(arm.time, "monotonic", side_effect=[0, 1, 36]), self.assertRaises(SystemExit):
            arm.observe(self.port, StringIO(), ADDRESS, BOOT)
        for lines in ([], ["WIFI source=ok"], [LIVE], ["WIFI source=ok", LIVE.replace(BOOT, "0"*16)],
                      ["WIFI source=ok", LIVE, READY], ["WIFI source=ok", LIVE, "DISPLAY halted"]):
            with patch.object(arm.bench, "serial_lines", return_value=lines), self.assertRaises(SystemExit):
                arm.observe(self.port, StringIO(), ADDRESS, BOOT)

    def test_log_observations_without_credentials(self):
        log = StringIO()
        rows = ["WIFI source=ok", LEASE, LIVE, LIVE, "DISPLAY state=OFFLINE"]
        with patch.object(arm.bench, "serial_lines", return_value=rows):
            arm.observe(self.port, log, ADDRESS, BOOT)
        self.port.write.assert_called_once_with(f"\nSOURCE {ADDRESS}\n".encode())
        self.assertEqual(log.getvalue().splitlines(), rows[2:])
        self.assertEqual(self.messages.getvalue(), "LIVE\n")


if __name__ == "__main__":
    unittest.main()
