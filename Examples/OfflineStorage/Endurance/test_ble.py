"""USB cursor, BLE evidence and timing checks using only host files."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ble import check, compare
from read_ble import Cursor
from test_report import synthetic

BOOT = "000000000000000a"
READ = (f"READ boot={BOOT} revision=1 limit=900 default=0 ppm=500 fault=0 warning=normal latest=none "
        "storage_fault=0 uncertain=0 armed=1 roundtrip_us=30000")
SAMPLE = ("ROOM seq=1 ms=5000 ppm=500 temp_mc=20200 rh_milli=35000 rev=1 limit=900 streak=0 "
          "archive=queued stack=4096 minimum=220000")
LOSS = "WIFI disconnected reason=8 rssi=-61"
TRACE = [SAMPLE, LOSS, SAMPLE.replace("seq=1 ms=5000 ppm=500", "seq=2 ms=10000 ppm=970").replace(
    "streak=0", "streak=1"), "WIFI lease"]
HIGH = READ.replace("ppm=500", "ppm=970").replace("normal", "pending")


def read(first, last, line=READ):
    return [f"COMMAND READ after={first}", line, f"END PASS after={last}"]


def disconnect(after):
    return [f"COMMAND DISCONNECT after={after}", "DOWN reason=534", f"END PASS after={after}"]


class Ble(unittest.TestCase):
    def test_cursor_ignores_partial_last_line(self):
        source = BytesIO((SAMPLE + "\n" + LOSS).encode())
        cursor = Cursor(source)
        self.assertEqual(cursor.refresh(), 1)
        pos = source.tell()
        source.seek(0, 2)
        source.write(("\n" + TRACE[2] + "\n").encode())
        source.seek(pos)
        self.assertEqual(cursor.refresh(), 3)
        self.assertEqual(cursor.elapsed, 5000)
        self.assertEqual(cursor.refresh(), 3)

    def test_boundaries(self):
        for value in READ, HIGH:
            rows = read(1, 1) + read(2, 3, value) + read(3, 4, HIGH) + disconnect(4)
            result = compare(TRACE, rows, BOOT)
            self.assertEqual(result["during_wifi_loss_us"][0]["n"], 1)
            self.assertEqual(result["crossed_conversion"], 1)
            self.assertEqual(result["roundtrip_us"]["n"], 3)

    def test_failure_and_automatic_reconnect(self):
        failed = ["COMMAND READ after=1", "FAIL stage=offline status=7", "END FAIL after=1"]
        rows = read(2, 2)
        rows[1:1] = ["DOWN reason=534", READ.replace("armed=1", "armed=0"), "CONNECTED target=RoomAir"]
        result = compare(TRACE, failed + rows + disconnect(4), BOOT)
        self.assertEqual((result["requests"], result["failed"], result["roundtrip_us"]["n"]), (2, 1, 1))
        for invalid in [read(2, 2, HIGH), read(3, 4), read(3, 2), read(0, 1), read(1, 1)[:-1],
                        read(2, 2, READ.replace("fault=0", "fault=1")),
                        read(1, 1, READ.replace("revision=1", "revision=3")),
                        read(1, 1, READ.replace(BOOT, "000000000000000b")),
                        read(1, 1, READ.replace("armed=1", "armed=0"))]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare(TRACE, invalid + disconnect(4), BOOT)

    def test_full_schedule(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            synthetic(folder)
            monitor = (folder / "01.txt").read_text().splitlines()
            points = [n+3 for n, line in enumerate(monitor, 1) if line == "WIFI drop=ESP_OK"]
            # In short interruptions the poll happens after the lease.
            rows = [row for n in points for row in read(n, n)] + disconnect(len(monitor))
            log = folder / "console.txt"
            log.write_text("\n".join(rows))
            self.assertEqual(check(folder, 12)["successes_by_hour"], [1] * 12)
            log.write_text("\n".join(rows[3:]))
            with self.assertRaisesRegex(ValueError, "full hour"):
                check(folder, 12)
            with self.assertRaisesRegex(ValueError, "long hold"):
                check(folder)


if __name__ == "__main__":
    unittest.main()
