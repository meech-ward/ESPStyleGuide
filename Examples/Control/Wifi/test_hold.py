"""Replay the sparse LED hold log and exercise hold.py with a simulated clock."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import unittest
from unittest.mock import call, patch

import hold
from exercise import require


FLASH = "FLASH verified elf=f031e04b0227b3f69d5d5e7fa4272eaa684be6ac0b80c3fc68fe47d9dddc2217"
HEADER = r"HOLD boot=[a-f0-9]{16} seconds=(\d+) interval_ms=100 expired=\d+"
SET = r"SET seq=(\d+) tick=(\d+) roundtrip_ms=(\d+\.\d{2})"
SUMMARY = (r"SUMMARY accepted=(\d+) skipped=(\d+) median_ms=(\d+\.\d{2}) max_ms=(\d+\.\d{2}) "
           r"max_interval_ms=(\d+\.\d{2}) late=(\d+) expiries=(\d+) pin=1 released=1")


def replay(text):
    lines = text.splitlines()
    require(len(lines) >= 3 and lines[0] == FLASH, "missing firmware identity or incomplete hold")
    header = re.fullmatch(HEADER, lines[1])
    require(header and 1 <= int(header[1]) <= 3600, lines[1])
    ticks = int(header[1]) * 10
    passed = lines[-1] == "PASS"
    if passed:
        lines.pop()
    summary = re.fullmatch(SUMMARY, lines[-1])
    require(summary, "missing summary or LED release")
    accepted, skipped = int(summary[1]), int(summary[2])
    median, maximum, interval = map(float, summary.group(3, 4, 5))
    late, expiries = int(summary[6]), int(summary[7])
    require(accepted > 0 and accepted + skipped == ticks, "command accounting")
    require(0 < median <= maximum and (interval > 0) == (accepted > 1), "invalid timing")
    require(expiries <= accepted and passed == (expiries == late == 0), "wrong hold outcome")

    previous, missed = 0, 0
    checkpoints = set(range(600, accepted + 1, 600))
    times = []
    for line in lines[2:-1]:
        row = re.fullmatch(SET, line)
        require(row, line)
        seq, tick, delay = int(row[1]), int(row[2]), float(row[3])
        require(previous < seq <= accepted and (delay >= 100 or seq in checkpoints), line)
        require(0 < delay <= maximum and (seq == accepted or interval >= delay), line)
        # The sender cannot start another SET until this reply. Each full
        # period spent waiting skips a tick. A late wakeup can skip more.
        already_skipped = tick - (seq - 1)
        require(missed <= already_skipped <= skipped and (seq != 1 or tick == 0), line)
        missed = already_skipped + int((delay - 0.005) // 100)
        if seq < accepted:
            require(missed <= skipped, "too few skipped ticks after slow reply")
        previous = seq
        checkpoints.discard(seq)
        times.append(delay)
    require(not checkpoints, f"missing periodic SET rows {checkpoints}")
    # hold.py logs every delay >= 100 ms and prints two decimal places.
    # A displayed 250.00 can fall on either side of the unrounded threshold.
    require(maximum <= 100 or maximum == max(times, default=0), "missing worst reply")
    require(sum(t > 250 for t in times) <= late <= sum(t >= 250 for t in times), "late count")
    if len(times) * 2 < accepted:
        require(median <= 100, "median contradicts the sparse log")
    return passed


class TestHold(unittest.TestCase):
    def test_recorded_failure(self):
        text = Path(__file__).with_name("results-hold.txt").read_text()
        self.assertFalse(replay(text))
        self.assertIn("seconds=600 ", text)
        self.assertRegex(text, r"skipped=[1-9]\d* ")
        self.assertRegex(text, r"late=[1-9]\d* ")

        for pattern, replacement in [
            (r"elf=\w+", "elf=" + "0" * 64),
            (r"^SET seq=600 .*\n", ""),
            (r"^(SET .*\n)", r"\1\1"),
            (r"^(SET .*\n)(SET .*\n)", r"\2\1"),
            (r"^SET ", "Rebooting...\nSET "),
            (r"tick=\d+", "tick=0"),
            (r"roundtrip_ms=\S+", "roundtrip_ms=0.10"),
            (r"accepted=\d+", "accepted=1"),
            (r"skipped=\d+", "skipped=0"),
            (r"median_ms=\S+", "median_ms=0.00"),
            (r"max_ms=\S+", "max_ms=20000.00"),
            (r"max_interval_ms=\S+", "max_interval_ms=1.00"),
            (r"late=\d+", "late=0"),
            (r"expiries=\d+", "expiries=6001"),
            (r"pin=1", "pin=0"),
            (r"released=1", "released=0"),
            (r"^SUMMARY .*", ""),
            (r"^(SUMMARY .*)", r"\1\nPASS"),
        ]:
            with self.subTest(pattern=pattern):
                bad = re.sub(pattern, replacement, text, count=1, flags=re.M)
                self.assertNotEqual(text, bad)
                with self.assertRaises(RuntimeError):
                    replay(bad)

    def test_sender(self):
        # A late round trip and a device expiry are independent measurements.
        for delay, expiries in [(155, 0), (155, 1), (255, 0)]:
            with self.subTest(delay=delay, expiries=expiries):
                self.simulate(delay, expiries)

    def simulate(self, delay, expiries):
        now, sent = 0.0, []

        def advance(seconds):
            nonlocal now
            now += seconds

        def apply(command, reply):
            sent.append(round(now * 1000))
            advance((delay if len(sent) == 2 else 5) / 1000)

        info = dict(boot="0123456789abcdef")
        initial = dict(percent="0", pin="1", expired="3")
        output = StringIO()
        success = delay < 250 and expiries == 0
        with patch.object(hold, "Client") as client, patch.object(hold, "time") as clock, redirect_stdout(output):
            clock.monotonic.side_effect = lambda: now
            clock.sleep.side_effect = advance
            peer = client.return_value.__enter__.return_value
            peer.status.side_effect = [info, initial, dict(initial, expired=str(3 + expiries)), info]
            peer.expect.side_effect = apply
            if success:
                hold.hold("fixture", 1)
            else:
                with self.assertRaisesRegex(RuntimeError, "timing target"):
                    hold.hold("fixture", 1)
        ticks = [0, 100] + list(range(300 if delay == 155 else 400, 1000, 100))
        self.assertEqual(sent, ticks + [905])
        release = len(ticks) + 1
        self.assertEqual(peer.expect.call_args_list, [
            call(f"SET {seq} 60", f"APPLIED seq={seq} percent=60 pin=0") for seq in range(1, release)
        ] + [call(f"SET {release} 0", f"APPLIED seq={release} percent=0 pin=1")])
        text = output.getvalue()
        self.assertIn(f"SET seq=2 tick=1 roundtrip_ms={delay}.00", text)
        self.assertIn(f"SUMMARY accepted={len(ticks)} skipped={10-len(ticks)} median_ms=5.00 "
                      f"max_ms={delay}.00 max_interval_ms={ticks[2] - 100}.00 "
                      f"late={int(delay >= 250)} expiries={expiries} pin=1 released=1", text)
        self.assertEqual(replay(FLASH + "\n" + text), success)


if __name__ == "__main__":
    unittest.main()
