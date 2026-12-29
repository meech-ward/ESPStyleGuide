"""Synthetic USB captures for the two-ended stream replay."""
import unittest

from replay_tcp import check, summary


IMAGES = {"plus": {"role": "ap", "elf": "a" * 64},
          "sense": {"role": "station", "elf": "b" * 64}}


def capture(restart=False, delay=3_000_000):
    def ready(role):
        elf = IMAGES["plus" if role == "ap" else "sense"]["elf"]
        return [f"{role} LINK boot role={role} elf={elf}",
                f"{role} LINK country=US channels=48",
                f"{role} LINK chip=0x00000306 fw=2.1.1 lib=2.14.3",
                f"{role} LINK initialized country=US channels=25,27,26 max_dbm=5 provisioned=0",
                f"{role} WIFI READY role={role} elf={elf}"]

    rows = ["ap RESET", "station RESET", *ready("ap"), *ready("station"),
            "ap TEST join", "ap LINK up=1 ms=1789", "ap WIFI ip=192.0.2.1",
            "station TEST join", "station LINK up=1 ms=4312", "station WIFI ip=192.0.2.2"]
    interrupted = None
    for run, elapsed in enumerate((1048576, 2097152, 524288)):
        if restart and run == 1:
            interrupted = len(rows)
            rows.extend(["ap RESET", *ready("ap"),
                         "station TCP END role=station run=3 bytes=91988 expected=262144 "
                         "elapsed_us=2770000 error=113",
                         "station LINK tcp=113 stack=6400 free=291456",
                         "station LINK up=0 ms=14000", "ap TEST rejoin",
                         "ap LINK up=1 ms=8900", "ap WIFI ip=192.0.2.1",
                         "station LINK up=1 ms=25000"])
        # The USB serial reader can see the station's END before the AP's.
        for role in (("ap", "station") if run == 0 else ("station", "ap")):
            duration = elapsed if role == "station" else elapsed - 12000
            rows.append(f"{role} TCP END role={role} run={run} bytes=262144 expected=262144 "
                        f"elapsed_us={duration} error=0")
            rows.append(f"{role} LINK tcp=0 stack={6400 - run * 16} free=291456")
    rows.extend(["test complete", "station RESET", "ap RESET", *ready("station"),
                 *ready("ap"), "test idle", "test done"])
    now = 0
    log = []
    for i, row in enumerate(rows):
        now += delay if i == interrupted else 1_000_000
        log.append(f"{now} {row}\n")
    return "".join(log)


class TcpReplay(unittest.TestCase):
    def test_totals_and_usb_interleaving(self):
        times = check(capture(), 3, IMAGES)
        self.assertEqual(times, [1048576, 2097152, 524288])
        self.assertEqual(summary(times),
                         "TCP rounds=3 bytes=786432 elapsed_us=3670016 total_mbps=1.714 "
                         "min_mbps=1.000 max_mbps=4.000 median_mbps=2.000")

    def test_every_row_required_exactly_once(self):
        for restart in (False, True):
            self.check_all_rows(restart)

    def check_all_rows(self, restart):
        rows = capture(restart).splitlines(keepends=True)
        for i, row in enumerate(rows):
            reset = f"{row.split()[0]} station RESET\n"
            for edit in ("", row * 2, row + reset):
                with self.subTest(row=row, edit=edit):
                    log = "".join(rows[:i] + [edit] + rows[i + 1:])
                    self.assertRaises(ValueError, check, log, 3, IMAGES, restart)

    def test_restart(self):
        log = capture(True)
        self.assertEqual(check(log, 3, IMAGES, True), check(capture(), 3, IMAGES))
        self.assertRaises(ValueError, check, log, 3, IMAGES)
        self.assertRaises(ValueError, check, capture(), 3, IMAGES, True)
        self.assertRaises(ValueError, check, capture(True, 2_999_999), 3, IMAGES, True)
        for before, after in [
            ("run=3", "run=0"), ("run=3", "run=2"),
            ("bytes=91988", "bytes=262144"), ("bytes=91988", "bytes=0"),
            ("error=113", "error=0"), ("tcp=113", "tcp=0"),
            ("ms=14000", "ms=25000"), ("ms=25000", "ms=10"),
            ("TEST rejoin", "TEST join"),
        ]:
            with self.subTest(before=before):
                self.assertRaises(ValueError, check, log.replace(before, after, 1), 3, IMAGES, True)

    def test_mismatches(self):
        log = capture()
        for before, after in [
            ("elf=aaa", "elf=aab"), ("max_dbm=5", "max_dbm=6"),
            ("2000000 station RESET", "0 station RESET"),
            ("role=ap run=0", "role=station run=0"),
            ("run=1", "run=2"), ("run=0", "run=4294967296"),
            ("bytes=262144", "bytes=262143"), ("expected=262144", "expected=262145"),
            ("elapsed_us=1048576", "elapsed_us=0"), ("elapsed_us=1036576", "elapsed_us=30000000"),
            ("error=0", "error=110"), ("tcp=0", "tcp=54"),
            ("stack=6384", "stack=6416"), ("free=291456", "free=0"),
        ]:
            with self.subTest(before=before):
                self.assertIn(before, log)
                self.assertRaises(ValueError, check, log.replace(before, after, 1), 3, IMAGES)
        self.assertRaises(ValueError, check, log.replace("run=1", "run=0"), 3, IMAGES)
        self.assertRaises(ValueError, check, log[:-1], 3, IMAGES)
        self.assertRaises(ValueError, check, log, 2, IMAGES)
        self.assertRaises(ValueError, check, log, 4, IMAGES)


if __name__ == "__main__":
    unittest.main()
