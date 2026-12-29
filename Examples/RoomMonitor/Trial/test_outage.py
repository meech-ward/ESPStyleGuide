"""Change one radio or display observation while leaving the other observers intact."""
from pathlib import Path
import unittest

from outage import check_outage


class Outage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parent / "outage"
        cls.monitor, cls.console, cls.panel = [
            (root / name).read_text() for name in ("monitor.txt", "console.txt", "panel.txt")
        ]

    def check(self, monitor=None, console=None, panel=None):
        return check_outage((self.monitor if monitor is None else monitor).splitlines(),
                            (self.console if console is None else console).splitlines(),
                            (self.panel if panel is None else panel).splitlines())

    def test_outage(self):
        self.assertEqual(self.check(), dict(
            offline_ids=list(range(7, 14)), conversion_span_ms=28320,
            read_windows=[7, 7, 9, 9, 12], edit_windows=[7, 9], save_service_us=[4758, 4821],
            minimum_ble_stack=4528, retained_seq=6, oldest_retained_s=38, first_live_and_ack=14))

    def test_station(self):
        # Move the new lease before the last offline conversion, keeping the same lease count.
        a, b = self.monitor.rsplit("WIFI lease\n", 1)
        earlier = a.replace("ROOM seq=13 ", "WIFI lease\nROOM seq=13 ") + b
        with self.assertRaisesRegex(ValueError, "post-lease"):
            self.check(monitor=earlier)
        for old, new in [("BLE edit att=0", "BLE edit att=129"), (" stack=4528", ""),
                         ("ARCHIVE open tls=0 flags=0\n", ""), ("rev=2 limit=900", "rev=2 limit=901"),
                         ("seq=14 result=ack", "seq=14 result=transport"),
                         ("ROOM seq=9 ", "BLE down reason=531\nBLE connected\nROOM seq=9 ")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                self.check(monitor=self.monitor.replace(old, new, 1))

    def test_console(self):
        for old, new in [("ppm=542", "ppm=541"), ("warning=awaiting", "warning=normal"),
                         ("AFTER seq=7", "AFTER seq=8"), ("SET ppm=900 att=0", "SET ppm=900 att=129"),
                         ("COMMAND SET 1000", "COMMAND SET 900"), ("revision=3", "revision=2"),
                         ("latest=saved", "latest=conflict"), ("linked=0", "linked=1")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                self.check(console=self.console.replace(old, new, 1))
        start = self.console.index("BEFORE seq=12\n")
        end = self.console.index("BEFORE seq=16\n")
        with self.assertRaises(ValueError):
            self.check(console=self.console[:start] + self.console[end:])

    def test_missing_console_row(self):
        rows = self.console.splitlines(keepends=True)
        for i in range(len(rows)):
            with self.subTest(row=i+1), self.assertRaises(ValueError):
                self.check(console="".join(rows[:i] + rows[i+1:]))

    def test_panel(self):
        for old, new in [("OFFLINE seq=6", "LIVE seq=6"), ("LIVE seq=14", "OFFLINE seq=14"),
                         ("OFFLINE seq=6", "OFFLINE seq=7"), ("ppm=535", "ppm=534")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                self.check(panel=self.panel.replace(old, new))


if __name__ == "__main__":
    unittest.main()
