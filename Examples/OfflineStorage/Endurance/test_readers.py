"""Check what the two USB observers retain, including startup and shutdown."""
from io import BytesIO, StringIO
import unittest
from unittest.mock import Mock, patch

import read_ble
import read_panel
from test_ble import READ, SAMPLE


class Readers(unittest.TestCase):
    def test_panel(self):
        log, port = StringIO(), Mock()
        view = "DISPLAY state=OFFLINE seq=2"
        with patch.object(read_panel.bench, "serial_lines", side_effect=[
                iter(["DISPLAY state=WAITING", "WIFI source=ok"]), iter(["other", view])]):
            read_panel.capture(port, log, "192.0.2.1")
        port.write.assert_called_once_with(b"\nSOURCE 192.0.2.1\n")
        self.assertEqual(log.getvalue(), view + "\n")
        for source in [[[]], [["WIFI source=ok"], ["DISPLAY halted error=ESP_FAIL"]]]:
            with self.assertRaises(SystemExit), patch.object(read_panel.bench, "serial_lines", side_effect=source):
                read_panel.capture(port, log, "192.0.2.1")

    def test_s3(self):
        log, port = StringIO(), Mock()
        cursor = read_ble.Cursor(BytesIO((SAMPLE + "\n").encode()))
        replies = [["echo", READ, "END PASS"], ["DOWN reason=534", "END PASS"]]
        with patch.object(read_ble.bench, "serial_lines", side_effect=replies), \
                patch.object(read_ble.time, "sleep"), \
                patch.object(read_ble.time, "monotonic", side_effect=[0, 0, 0, 0, 1, 43201, 43201]):
            read_ble.capture(port, cursor, log)
        self.assertEqual([c.args[0] for c in port.write.call_args_list], [b"\nREAD\n", b"\nDISCONNECT\n"])
        self.assertEqual(log.getvalue().splitlines(), ["COMMAND READ after=1", READ, "END PASS after=1",
                                                      "COMMAND DISCONNECT after=1", "DOWN reason=534",
                                                      "END PASS after=1"])


if __name__ == "__main__":
    unittest.main()
