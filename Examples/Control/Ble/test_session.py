"""Exercise offline replay with the recorded checks and targeted damage."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import unittest

from session import MARGINS, observation, summarize


class Replay(unittest.TestCase):
    recording = Path(__file__).with_name("results.txt").read_text()

    def test_recordings(self):
        # Fixed minima for the stored runs only. Fresh sessions have their own margins.
        for suffix, checks, width, c6, central in (
                ("", 10, 2, (391992, 388680, 376832, 4864, 4104), (286304, 286272, 245760, 4440, 3096)),
                ("-plus-run", 3, 5, (392016, 388712, 368640, 4976, 4064), (286120, 286088, 245760, 4608, 3096)),
                ("-sense-run", 5, 5, (392012, 388720, 368640, 4864, 4064), (285648, 285616, 245760, 4432, 3088)),
                ("-sense-hold", 1, 5, (392000, 388720, 368640, 4864, 4064), (285648, 285616, 245760, 4432, 3088)),
                ("-air-check", 3, 5, (392252, 388952, 376832, 4976, 4076), (285648, 285616, 245760, 4432, 3088))):
            rows = Path(__file__).with_name(f"results{suffix}.txt").read_text().splitlines()
            with self.subTest(suffix=suffix), redirect_stdout(StringIO()) as output:
                summarize(rows, checks, hold=suffix == "-sense-hold", width=width)
                self.assertEqual(rows[-3:], output.getvalue().splitlines())
                for role, expected in (("peripheral", c6), ("central", central)):
                    reports = [observation(row) for row in rows if row.startswith(f"BLE role={role} ")]
                    self.assertEqual(tuple(min(int(r[key]) for r in reports) for key in MARGINS), expected)

    def test_interrupted_and_recovered(self):
        self.check_drops("results-abrupt.txt", 2)
        self.check_drops("results-sense-drop.txt", 5)

    def check_drops(self, filename, width):
        self.check_drop_log(Path(__file__).with_name(filename).read_text(), width)

    def check_drop_log(self, text, width):
        # Both USB observations bracket disconnect detection on the C6.
        # They are host observations, independent of the device expiry ages.
        expected = {
            2: [(354, 2959, 254), (354, 2959, 254), (355, 2959, 250)],
            5: [(363, 2962, 252), (362, 2962, 250), (363, 2962, 252)],
        }
        rows = iter(text.splitlines())
        identities = {}

        def event(kind):
            row = next(rows, "")
            self.assertTrue(row.startswith(kind + " "), f"Expected {kind}, got {row}")
            return observation(row)

        def hello(role):
            info = event("BLE")
            self.assertEqual(info["role"], role)
            identity = info["id"], info["sdk"], info["elf"]
            self.assertEqual(identity, identities.setdefault(role, identity))

        def state(kind, percent):
            values = event(kind)
            self.assertEqual(values["percent"], str(percent))
            self.assertEqual(values["on"], str(int(bool(percent))))
            return tuple(int(values[k]) for k in ("disconnects", "cutoffs", "expiries", "last_age_ms"))

        previous = None
        for run, (first, second, age) in enumerate(expected[width], 1):
            hello("peripheral")
            start = state("LED", 0)
            if previous is not None:
                self.assertEqual(start, previous)
            drops, cutoffs, expiries, _ = start
            hello("central")
            event("CONNECTED")
            self.assertEqual(state("READ", 0), start)
            command = event("WRITE")
            self.assertEqual(tuple(int(command[k]) for k in ("seq", "percent", "bytes", "att")),
                             (1, 75, width, 0))
            self.assertEqual(state("READ", 75), start)
            self.assertEqual(next(rows, None), "DROP restarting")
            hello("peripheral")
            expiry = (expiries + 1) % 256
            self.assertEqual(state("LED", 0), (drops, cutoffs, expiry, age))
            self.assertEqual(next(rows, None), f"first observation ms {first}")
            hello("peripheral")
            previous = (drops + 1) % 256, cutoffs, expiry, age
            self.assertEqual(state("LED", 0), previous)
            self.assertEqual(next(rows, None), f"second observation ms {second}")
            self.assertEqual(next(rows, None), f"ABRUPT PASS {run}")

        final = list(rows)
        self.assertGreater(len(final), 2)
        self.assertEqual(final[1], f"READ percent=0 on=0 disconnects={previous[0]} cutoffs={previous[1]} "
                                   f"expiries={previous[2]} last_age_ms={previous[3]}")
        with redirect_stdout(StringIO()):
            summarize(final, 1, width=width, fragment=True)
        last = observation(final[-2])
        self.assertEqual((last["id"], last["sdk"], last["elf"]), identities["central"])

    def test_drop_damage(self):
        text = Path(__file__).with_name("results-sense-drop.txt").read_text()
        for before, after in (("first observation ms 363", "abort() was called at PC 0x42001234"),
                              ("second observation ms 2962\n", ""),
                              ("first observation ms 362", "first observation ms 20"),
                              ("second observation ms 2962", "second observation ms 363"),
                              ("BLE role=peripheral", "ESP_ERROR_CHECK failed\nBLE role=peripheral"),
                              ("app_stack_left=4864", "app_stack_left=1"),
                              ("roundtrip_us=27815", "roundtrip_us=999999999"),
                              ("READ percent=75 on=1", "READ percent=75 on=0")):
            self.assertIn(before, text)
            with self.subTest(before=before), self.assertRaises((AssertionError, SystemExit)):
                self.check_drop_log(text.replace(before, after, 1), 5)

    def test_margins_and_times(self):
        text = Path(__file__).with_name("results-sense-hold.txt").read_text()
        for key in (*MARGINS, "roundtrip_us", "scan_link_us", "discovery_us"):
            for value in (0, 1 if key in MARGINS else 999999999):
                damaged = re.sub(rf"\b{key}=\d+", f"{key}={value}", text, count=1)
                self.assertNotEqual(text, damaged)
                with self.subTest(key=key, value=value), self.assertRaises(SystemExit):
                    summarize(damaged.splitlines(), 1, hold=True)
        for before, after in (("free=285648 min=285616 largest=245760 app_stack_left=4432 host_stack_left=3088",
                               "free=0 min=0 largest=0 app_stack_left=0 host_stack_left=0"),
                              ("min=285616", "min=285652"),
                              ("largest=245760", "largest=400000"),
                              ("host_stack_left=3088", "host_stack_left=3088 host_stack_left=0"),
                              ("READ percent=60", "E (50000) task_wdt: Task watchdog got triggered.\nREAD percent=60")):
            self.assertIn(before, text)
            with self.subTest(before=before), self.assertRaises(SystemExit):
                summarize(text.replace(before, after, 1).splitlines(), 1, hold=True)

    def test_session_continuity(self):
        text = Path(__file__).with_name("results-sense-hold.txt").read_text()
        for before, after in [("seq=256", "seq=0"), ("bytes=5", "bytes=2"),
                              ("att=128", "att=0"), ("id=sense", "id=plus"),
                              ("READ percent=60", "Rebooting...\nREAD percent=60"),
                              ("accepted 301", "accepted 300")]:
            with self.subTest(before=before), self.assertRaises(SystemExit):
                self.assertIn(before, text)
                summarize(text.replace(before, after, 1).splitlines(), 1, hold=True)
        raw = self.recording
        for before, after in [("disconnects=10 ", "disconnects=0 "),
                              ("elf=48fa", "elf=ab12"), ("expiries=10 ", "expiries=0 ")]:
            with self.subTest(before=before), self.assertRaises(SystemExit):
                self.assertIn(before, raw)
                summarize(raw.replace(before, after, 1).splitlines(), 10, width=2)

    def test_damaged(self):
        for before, after in [("att=128", "att=0"), ("on=1", "on=0"),
                              ("cutoffs=1", "cutoffs=0"), ("last_age_ms=250", "last_age_ms=500"),
                              ("END PASS", "END FAIL")]:
            with self.subTest(before=before), self.assertRaises(SystemExit):
                self.assertIn(before, self.recording)
                summarize(self.recording.replace(before, after, 1).splitlines(), 10, width=2)

    def test_missing_final_marker(self):
        with self.assertRaises(SystemExit):
            summarize(self.recording.rsplit("END PASS", 1)[0].splitlines(), 10, width=2)


if __name__ == "__main__":
    unittest.main()
