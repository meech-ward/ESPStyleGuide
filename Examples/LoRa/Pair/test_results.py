"""Recompute the two-board trial from the public application transcripts."""
from pathlib import Path
import re
from statistics import median
import unittest

from replay import read, verify_check, verify_pair


HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
BUILDS = {"esp32s3": "s3-b2b", "esp32c6": "c6-header"}


def digest(chip):
    path = f".build/{BUILDS[chip]}/{chip}/wio_pair.elf"
    entries = (line.split() for line in (HERE / "images.sha256").read_text().splitlines())
    value, = [value for value, name in entries if name == path]
    return value


def values(lines, pattern):
    return [int(m[1]) for line in lines if (m := re.search(pattern, line))]


class Bench(unittest.TestCase):
    def test_pilot_and_receive_only(self):
        for chip in BUILDS:
            verify_check(read(RESULTS / "check" / f"{chip}.txt"), chip, digest(chip))
        pilot = RESULTS / "pilot"
        verify_check(read(pilot / "s3-check.txt"), "esp32s3", digest("esp32s3"))
        verify_pair("normal", read(pilot / "esp32s3.txt"), read(pilot / "esp32c6.txt"),
                    digest("esp32s3"), digest("esp32c6"))

    def test_radio_trials(self):
        seen = set()
        times, missed = [], []
        logs = {chip: [] for chip in BUILDS}
        for tx, rx in (("esp32c6", "esp32s3"), ("esp32s3", "esp32c6")):
            for trial in ("normal", "drop", "mismatch", "interrupt", "recovery"):
                directory = RESULTS / f"{tx[-2:]}-{trial}"
                sender, listener = [read(directory / f"{chip}.txt") for chip in (tx, rx)]
                reboot = None
                if trial == "interrupt":
                    reboot = read(directory / "reboot" / f"{rx}.txt")
                    self.assertEqual(sender[-2], "PAIR unconfirmed seq=6 sent=8")
                mode = "normal" if trial == "recovery" else trial
                verify_pair(mode, sender, listener, digest(tx), digest(rx), reboot)
                run = sender[1].split()[-1]
                self.assertNotIn(run, seen)
                seen.add(run)
                logs[tx].extend(sender)
                logs[rx].extend(listener)
                times.extend(values(sender, r"^PAIR ack .* ms=(\d+)"))
                failures = values(sender, r"^PAIR missed .* ms=(\d+)")
                if trial == "drop":
                    self.assertEqual(failures, [390])
                missed.extend(failures)

        self.assertEqual((len(times), min(times), median(times), max(times)), (58, 111, 121, 126))
        self.assertEqual((len(missed), min(missed), max(missed)), (14, 389, 396))
        for chip, stack, low, high in (("esp32s3", 3188, -59, -59), ("esp32c6", 3664, -59, -58)):
            self.assertEqual(min(values(logs[chip], r"end stack=(\d+)")), stack)
            levels = values(logs[chip], r"rssi=(-?\d+)")
            self.assertEqual((min(levels), max(levels)), (low, high))


if __name__ == "__main__":
    unittest.main()
