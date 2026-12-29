"""Cross-check two rotations against virtual USB and HTTP observers."""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import study
from Rotation import trace


BOOT = "ab" * 8
CONTROL = 67


def fixture(folder):
    monitor = [f"ROOM boot={BOOT} storage=0 station=0 elf={'b' * 64}"]
    writes, stamps, web = [], [], []
    radio = ["BEGIN target=0 command=CONNECT start_us=1", "CONNECTED target=RoomAir", "END PASS end_us=100"]
    revision = 1
    for i in range(1, CONTROL + 1):
        begin = i * 5_000_000
        length = 60_000 if i in (1, 64) else 2000
        writes.append(f"APPEND seq={i} begin_us={begin} end_us={begin+length} erases={int(length > 2000)}")
        monitor.extend([f"ROOM seq={i} ms={begin//1000} ppm=520 temp_mc=23000 rh_milli=43000 rev={revision} "
                        "limit=1000 streak=0 archive=queued stack=4000 minimum=150000",
                        f"STORE saved boot={BOOT} seq={i} depth=1 us={length} stack=3000"])
        if i not in (64, CONTROL):
            continue
        # The clocks deliberately have different origins. A reply timestamp
        # is observed anywhere between the start and end of each request.
        for offset in (-100_000, 100_000):
            stamp = begin + offset
            stamps.append(f"{stamp+19900},{stamp+20100},{stamp}")
        t = begin + 1_000_000
        web.append(f"{t-1000},{t+length+500},{BOOT},{i},{(begin+length)//1000},{length//1000},{revision}")
        t = begin + 20_000
        radio.extend([f"BEGIN target={i} command=READ start_us={t-50000}",
                      f"READ boot={BOOT} revision={revision} limit=1000 default=0 ppm=520 fault=0 "
                      "warning=normal latest=none storage_fault=0 uncertain=0 armed=1 roundtrip_us=28000",
                      f"END PASS end_us={t-20000}",
                      f"BEGIN target={i} command=SET ppm=1000 start_us={t-5000}",
                      f"SET ppm=1000 att=0 roundtrip_us={length+4000}", f"END PASS end_us={t+length+1000}"])
        revision += 1
        monitor.append("BLE edit att=0 service_us=501")
    radio.extend(["BEGIN target=0 command=DISCONNECT start_us=340000000", "END PASS end_us=340010000"])
    for name, rows in zip(study.FILES, (writes, stamps, web, radio)):
        (folder / name).write_text("\n".join(rows) + "\n")
    return ("\n".join(monitor) + "\n").encode()


class TestStudy(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.data = fixture(self.folder)

    def test_study(self):
        result = study.verify(self.folder, self.data)
        self.assertEqual(result["rotations"], [1, 64])
        self.assertEqual(result["timing"]["SET"]["rotation"]["overlap_counts"], {"overlap": 1})
        self.assertEqual(result["timing"]["SET"]["control"]["overlapping_rtt_us"]["min"], 6000)
        self.assertEqual(result["timing"]["READ"]["rotation"]["overlap_counts"], {"outside": 1})
        self.assertEqual(result["timing"]["GET"]["rotation"]["rtt_us"]["max"], 61_500)
        self.assertEqual(result["timing"]["SET"]["rotation"]["edit_service_us"]["max"], 501)

    def test_wrong_peer_or_timing(self):
        for name, old, new in [("console", "command=SET ppm=1000", "command=SET ppm=1200"),
                               ("console", BOOT, "0" * 16), ("web", BOOT, "a"*16),
                               ("stamps", "319900000", "319910000"), ("writes", "erases=1", "erases=0"),
                               ("writes", "end_us=5060000", "end_us=5070000")]:
            path = self.folder / name
            text = path.read_text()
            self.assertIn(old, text)
            path.write_text(text.replace(old, new, 1))
            with self.subTest(name=name, old=old), self.assertRaises(ValueError):
                study.verify(self.folder, self.data)
            path.write_text(text)

    def test_trace(self):
        class Port:
            def __init__(self):
                self.sent = []

            def write(self, value):
                self.sent.append(value)

            def read_until(self):
                return b""

        port = Port()
        writes, stamps = StringIO(), StringIO()
        observer = trace.Trace(port, writes, stamps)
        lines = ["APPEND seq=5 begin_us=500 end_us=800 erases=1", "ROOM seq=7 ms=20 ",
                 "WIFI stamp_us=30000"]
        with patch.object(trace.bench, "serial_lines", return_value=iter(lines)), \
                patch.object(trace, "now_us", side_effect=[100, 3_800_000, 4_000_000, 4_010_000]):
            events = observer.lines(10)
            self.assertEqual(next(events), lines[1])
            observer.read_until()
            observer.read_until()
            self.assertEqual(list(events), [])
        self.assertEqual(port.sent, [b"\nSTAMP\n"])
        self.assertEqual(writes.getvalue().splitlines(), lines[:1])
        self.assertEqual(stamps.getvalue(), "3800000,4010000,30000\n")


if __name__ == "__main__":
    unittest.main()
