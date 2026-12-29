"""Exercise the offline checker against a real hold and a synthetic twelve-hour schedule."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from report import HOUR, report, validate

LONG = Path(__file__).resolve().parents[1] / "Delivery/results/long"


def synthetic(folder):
    boot = "000000000000000a"
    lines = [f"ROOM boot={boot} storage=0 station=0 elf={'1' * 64}", "STORE ready depth=0 capacity=3969",
             "TIME OK", "WIFI lease", "ROOM HTTP status=0 port=80", "WIFI source=ok"]
    csv = ["boot,sequence,time_ms,ppm,temp_mc,rh_milli"]
    server = []
    released = due = 0
    for seq in range(1, 8642):
        ms = seq * 5000
        hour, second = divmod((seq - 1) * 5, 3600)
        lines += [f"ROOM seq={seq} ms={ms} ppm=500 temp_mc=20200 rh_milli=35000 rev=1 limit=900 streak=0 "
                  f"archive=queued stack=4096 minimum={220000-seq}",
                  f"STORE saved boot={boot} seq={seq} depth={seq-released} us=400 stack=3000"]
        csv.append(f"{boot},{seq},{ms},500,20200,35000")
        if hour in (0, 6) and 60 < second <= 660:
            if second < 660:
                continue
            lines.append("WIFI lease")
        while released < seq:
            released += 1
            key = f"boot={boot} seq={released}"
            lines += [f"SEND {key} result=ack us={300000+released} stack=4110",
                      f"STORE released {key} depth={seq-released} us=500 stack=2976"]
            server.append(f"ARCHIVE {key} effect=stored")
        if second == 60:
            drop = ["WIFI disconnected reason=8 rssi=-60", "WIFI drop=ESP_OK"]
            lines.extend(drop if hour % 2 else reversed(drop))
            if hour not in (0, 6):
                lines.append("WIFI lease")
        elif hour < 12 and ms >= due:
            due = ms + 60_000
            if not (hour == 2 and 125 <= second <= 305):  # Four missing replies.
                heap = 240000 - hour * 100 + second // 60
                lines.append(f"WIFI status=ESP_OK rssi=-55 heap={heap} stack={3210-hour}")
    for name, data in [("01.txt", lines), ("server.txt", server), ("readings.csv", csv)]:
        (folder / name).write_text("\n".join(data) + "\n")


class Endurance(unittest.TestCase):
    def test_historical(self):
        result = report(LONG)
        outage, = result["outages"]
        self.assertEqual(outage["offline_conversions"], 127)
        self.assertEqual(outage["lease_to_empty_ms"], [99420, 109220])
        self.assertEqual(result["delivery"]["receiver"]["effects"], {"stored": 165, "repeat": 1})
        self.assertEqual(result["gap_ms"]["max"], 4910)
        self.assertEqual(result["minimum_stack_bytes"]["storage"], 2876)
        self.assertEqual(result["running_minimum_internal_heap_bytes"]["last"], 182044)
        self.assertIsNone(result["live_heap_bytes"])
        self.assertEqual(result["latency_us"]["saved"]["all"]["p95"], 1245)
        self.assertEqual(result["latency_us"]["released"]["all"]["median"], 6394)
        with self.assertRaisesRegex(ValueError, "twelve hours"):
            report(LONG, 12)

    def test_damaged(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            originals = {name: (LONG / name).read_text() for name in ("01.txt", "readings.csv", "server.txt")}
            for name, data in originals.items():
                (folder / name).write_text(data)
            for name, old, new in [("01.txt", "WIFI disconnected", "lost"),
                                   ("01.txt", "TIME OK", "missing"), ("01.txt", "capacity=3969", "capacity=3970"),
                                   ("01.txt", "WIFI drop=ESP_OK", "WIFI drop=ESP_FAIL"),
                                   ("01.txt", "stack=2876", "stack=0"),
                                   ("01.txt", "minimum=182044", "minimum=900000"),
                                   ("server.txt", "effect=stored", "effect=repeat"),
                                   ("readings.csv", ",567,", ",568,")]:
                with self.subTest(change=old):
                    self.assertIn(old, originals[name])
                    (folder / name).write_text(originals[name].replace(old, new, 1))
                    with self.assertRaises(ValueError):
                        report(folder)
                    (folder / name).write_text(originals[name])

    def test_schedule(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            synthetic(folder)
            result = report(folder, 12)
            path = folder / "01.txt"
            good = path.read_text()
            path.write_text("".join(line for line in good.splitlines(True)
                                    if not (line.startswith("WIFI status=") and "stack=3207" in line)))
            with self.assertRaisesRegex(ValueError, "full hour"):
                report(folder, 12)
            path.write_text(good.replace("stack=3210", "stack=0", 1))
            with self.assertRaisesRegex(ValueError, "STATUS"):
                report(folder, 12)
        heap = result["live_heap_bytes"]
        self.assertEqual(heap["expected_by_hour"], [50, 60, 60, 60, 60, 60] * 2)
        self.assertEqual(heap["paired_by_hour"][2], 56)
        self.assertEqual((heap["paired"], heap["missing"]), (696, 4))
        self.assertEqual(result["minimum_stack_bytes"]["station"], 3199)
        self.assertEqual(heap["first_hour"], dict(n=50, min=240000, median=240034.5, p95=240057, max=240059))
        self.assertEqual(heap["last_hour"], dict(n=60, min=238900, median=238929.5, p95=238956, max=238959))
        self.assertEqual(heap["median_change"], -1105)
        events = result["outages"]
        self.assertEqual([e["offline_conversions"] for e in events], [120, 0, 0, 0, 0, 0] * 2)
        self.assertEqual(result["span_ms"], 12 * HOUR)
        self.assertEqual(result["latency_us"]["send"]["first_tenth"]["p95"], 300821)
        self.assertEqual(result["latency_us"]["send"]["last_tenth"]["max"], 308641)
        for duration, rows, stale in [(12 * HOUR - 1, events, []), (12 * HOUR, events, [99]),
                                      (12 * HOUR, events[:-1], [])]:
            with self.assertRaises(ValueError):
                validate(12, duration, rows, stale)
        for index, change in [(6, dict(disconnect_to_lease_ms=[0, 5000])), (4, dict(deliberate=False)),
                              (0, dict(after_ms=59999)), (9, dict(after_ms=9 * HOUR + 180001))]:
            rows = events.copy()
            rows[index] = dict(rows[index], **change)
            with self.assertRaises(ValueError):
                validate(12, 12 * HOUR, rows, [])


if __name__ == "__main__":
    unittest.main()
