from io import StringIO
from ipaddress import IPv4Address
import unittest
from unittest.mock import MagicMock, patch

from capture import bench, capture


class Capture(unittest.TestCase):
    def drive(self, rows, address="192.168.10.1"):
        port, output = MagicMock(), StringIO()
        with patch.object(bench, "serial_lines", side_effect=[["WIFI source=ok"], rows]):
            capture(port, output, IPv4Address(address), 1)
        port.write.assert_called_once_with(b"\nSOURCE 192.168.10.1\n")
        return output.getvalue()

    def test_complete(self):
        rows = ["DISPLAY state=WAITING poll=0 end"]
        for n in range(1, 49):
            rows.extend([f"FETCH n={n} mode=fresh", "WIFI private diagnostic",
                         f"DISPLAY state=LIVE poll={n-1} old", f"DISPLAY state=LIVE poll={n} end"])
        result = self.drive(rows + ["FETCH n=49 mode=fresh"])
        self.assertNotIn("WIFI", result)
        self.assertEqual(result.count("FETCH "), 48)
        self.assertTrue(result.endswith(" poll=48 end\n"))

    def test_interrupt(self):
        for rows in [[], ["FETCH n=2 mode=reuse"], ["FETCH n=1 mode=fresh", "rst:0x01"]]:
            with self.assertRaises(SystemExit):
                self.drive(rows)
        with self.assertRaisesRegex(SystemExit, "private"):
            self.drive([], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
