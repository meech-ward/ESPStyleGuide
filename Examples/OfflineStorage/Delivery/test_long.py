"""Change single observations in memory, independently of the delivery checksum."""
from pathlib import Path
import re
import unittest

from check_long import check
from views import web


class LongHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parent / "results/long"
        cls.lines, cls.console, cls.panel, cls.polls = [(root / name).read_text().splitlines()
                                                      for name in ("01.txt", "console.txt", "panel.txt", "web.txt")]
        cls.boot = cls.lines[0].split()[1][5:]

    def test_complete(self):
        result = check(self.lines, self.console, self.panel)
        self.assertEqual(result["load"]["conversions"], 165)
        self.assertEqual(result["load"]["peak_depth"], 127)
        self.assertEqual(result["load"]["saved_during_hold_us"]["median"], 569)
        self.assertEqual(result["load"]["saved_outside_hold_us"]["median"], 703)
        self.assertEqual(result["load"]["released_us"]["median"], 6394)
        self.assertEqual(result["station"]["offline_first"], 6)
        self.assertEqual(result["station"]["offline_last"], 132)
        self.assertEqual(result["station"]["disconnect_to_lease_ms"], [597480, 607021])
        self.assertEqual(result["station"]["lease_to_last_offline_release_ms"], [85260, 95060])
        self.assertEqual(result["station"]["lease_to_empty_ms"], [99420, 109220])
        self.assertEqual(result["station"]["first_empty_release"], 154)
        self.assertEqual(result["station"]["serialized_to_last_offline_release_us"], 91518851)
        self.assertEqual(result["station"]["serialized_to_empty_us"], 107431453)
        self.assertEqual(result["panel"]["retained_seq"], 4)
        self.assertEqual(result["panel"]["offline_age_span_s"], 601)
        self.assertEqual(result["panel"]["resumed_seq"], 132)
        self.assertEqual(result["panel"]["non_hold_offline_rows"], 7)
        self.assertEqual(result["panel"]["polls_after_resume"], 120)
        self.assertEqual(result["panel"]["offline_polls_after_resume"], 6)
        self.assertEqual(result["panel"]["retained_per_offline_poll_after_resume"], [132, 134, 137, 144, 160, 164])
        self.assertEqual(result["ble"]["edit_service_us"], [11010, 4787])
        self.assertEqual(result["ble"]["read_roundtrip_us"]["n"], 21)
        self.assertEqual(result["ble"]["offline_read_windows"], [9, 9, 17, 36, 55, 63, 64, 81, 96, 119, 128])
        self.assertEqual(result["ble"]["catchup_read_windows"], [134, 136, 138, 140, 142, 142])
        observer = web(self.polls, self.boot, result["station"], self.lines)
        self.assertEqual((observer["released_at_start"], observer["released_at_end"]), (9, 149))

    def test_early_rejoin(self):
        for seq in (100, 132):  # Moving by just one sample still brackets 600 seconds.
            lines = self.lines.copy()
            lines.pop(len(lines) - 1 - lines[::-1].index("WIFI lease"))
            before = next(i for i, line in enumerate(lines) if line.startswith(f"ROOM seq={seq} "))
            lines.insert(before, "WIFI lease")
            with self.subTest(seq=seq), self.assertRaises(ValueError):
                check(lines, self.console, self.panel)

    def test_disconnect_order(self):
        for target in ("ROOM seq=2 ", "ROOM seq=132 ", "WIFI disconnected "):
            lines = self.lines.copy()
            lines.remove("WIFI drop=ESP_OK")
            lines.insert(next(i for i, s in enumerate(lines) if s.startswith(target)), "WIFI drop=ESP_OK")
            if target.startswith("WIFI"):  # Confirmation can precede the callback.
                check(lines, self.console, self.panel)
            else:
                with self.subTest(target=target), self.assertRaises(ValueError):
                    check(lines, self.console, self.panel)

    def test_serialized_work(self):
        lines = [s.replace("us=659007", "us=5659007") for s in self.lines]
        with self.assertRaisesRegex(ValueError, "serialized work"):
            check(lines, self.console, self.panel)

    def test_monitor(self):
        for old, new in [("WIFI drop=ESP_OK", "WIFI drop=ESP_FAIL"),
                         ("ROOM seq=63 ", "ROOM seq=62 "), ("depth=50 ", "depth=51 "),
                         ("rev=2 limit=900", "rev=2 limit=1000"),
                         ("BLE edit att=0", "BLE edit att=129"),
                         ("BLE connected", "BLE reset reason=8")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                changed = "\n".join(self.lines).replace(old, new, 1)
                check(changed.splitlines(), self.console, self.panel)

    def test_console(self):
        for old, new in [("AFTER seq=119", "AFTER seq=120"), ("linked=0", "linked=1"),
                         ("warning=awaiting", "warning=normal"), ("SET ppm=900 att=0", "SET ppm=900 att=129"),
                         ("COMMAND SET 1000", "COMMAND SET 900"), ("revision=3", "revision=2")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                changed = "\n".join(self.console).replace(old, new, 1)
                check(self.lines, changed.splitlines(), self.panel)

    def test_display(self):
        for old, new in [("OFFLINE seq=4 ", "OFFLINE seq=5 "), ("ppm=540 ", "ppm=541 ")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                changed = [line.replace(old, new) for line in self.panel]
                check(self.lines, self.console, changed)
        last = max(i for i, line in enumerate(self.panel) if "OFFLINE seq=4 " in line)
        with self.assertRaises(ValueError):
            check(self.lines, self.console, self.panel[:last + 1])
        with self.assertRaises(ValueError):
            check(self.lines, self.console, ["DISPLAY halted error=ESP_FAIL", *self.panel])
        for state in ("OFFLINE", "BAD DATA", "SENSOR"):
            rows = [r.replace("LIVE", state) if 133 <= int(r.split()[2][4:]) <= 164 else r for r in self.panel]
            with self.subTest(state=state), self.assertRaises(ValueError):
                check(self.lines, self.console, rows)

    def test_web_windows(self):
        window = check(self.lines, self.console, self.panel)["station"]
        for old, new in [("sent=9 ", "sent=0 "), ("sent=9 ", "sent=132 "),
                         ("sent=149 ", "sent=154 "), ("min_heap=186568", "min_heap=1")]:
            polls = [line.replace(old, new) for line in self.polls]
            with self.subTest(change=new), self.assertRaises(ValueError):
                web(polls, self.boot, window, self.lines)

        # Keep every value valid in its sample window but repeat one sequence
        # for more than its observed lifetime, including a revised verdict.
        frozen = [re.sub(r"poll=\d+ ", f"poll={i + 1} ", self.polls[43]) if 43 <= i < 84 else line
                  for i, line in enumerate(self.polls)]
        count = len({line.split()[2] for line in frozen[:-1]})
        frozen[-1] = frozen[-1].replace("23 panel", f"{count} panel")
        with self.assertRaisesRegex(ValueError, "frozen"):
            web(frozen, self.boot, window, self.lines)


if __name__ == "__main__":
    unittest.main()
