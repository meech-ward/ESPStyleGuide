"""Synthetic timer reports and USB command flow. No SDK, port or SSH required."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import replay
import run


ELF = "ab" * 32
TOKEN = "0000002a"
LIGHT = [99100, 499950, 1000050]
DEEP = [590100, 1590200, 3090300]


def transcript(mode, chip="esp32s3"):
    image = f"WAKE image chip={chip} elf={ELF}"
    rows = [image, "WAKE idle", f"WAKE armed {mode.upper()} {TOKEN}", image]
    if mode == "damage":
        return rows + [f"WAKE stopped reason=invalid-record observed={TOKEN} reset=deep"]
    return rows + [
        f"WAKE recovered run={TOKEN} reset=deep timer_bit=16",
        "WAKE light step=1 request_us=100000 elapsed_us=99100 uptime_us=2010000 causes=16",
        "WAKE light step=2 request_us=500000 elapsed_us=499950 uptime_us=2510000 causes=16",
        "WAKE light step=3 request_us=1000000 elapsed_us=1000050 uptime_us=3510100 causes=16",
        "WAKE deep step=1 request_us=500000 elapsed_us=590100 uptime_us=4200 causes=16",
        "WAKE deep step=2 request_us=1500000 elapsed_us=1590200 uptime_us=4100 causes=16",
        "WAKE deep step=3 request_us=3000000 elapsed_us=3090300 uptime_us=4600 causes=16",
        "WAKE end stack=3156",
    ]


class Replay(unittest.TestCase):
    def rejected(self, rows, mode):
        with self.assertRaises(ValueError, msg=str(rows)):
            replay.verify(rows, "esp32s3", ELF, mode)

    def test_complete_and_interrupted(self):
        for mode in ("run", "damage"):
            expected = (TOKEN, LIGHT, DEEP) if mode == "run" else (TOKEN, [], [])
            for chip in ("esp32c6", "esp32s3"):
                self.assertEqual(replay.verify(transcript(mode, chip), chip, ELF, mode), expected)
            rows = transcript(mode)
            self.rejected(rows[:3] + ["WAKE rejected"] + rows[3:], mode)
            for i in range(len(rows)):
                self.rejected(rows[:i] + rows[i + 1:], mode)
                self.rejected(rows[:i] + [rows[i]] + rows[i:], mode)
                if i:
                    swapped = rows.copy()
                    swapped[i - 1], swapped[i] = swapped[i], swapped[i - 1]
                    self.rejected(swapped, mode)

    def test_identity_and_result(self):
        for mode in ("run", "damage"):
            rows = transcript(mode)
            for index, old, new in (
                (0, "esp32s3", "esp32c6"), (0, ELF, "cd" * 32), (1, "idle", "rejected"),
                (2, mode.upper(), "SHOW"), (2, TOKEN, "00000000"),
                (3, "esp32s3", "esp32c6"), (3, ELF, "cd" * 32),
                (4, TOKEN, "0000002b"), (4, "reset=deep", "reset=software"),
            ):
                changed = rows.copy()
                changed[index] = changed[index].replace(old, new)
                self.rejected(changed, mode)
            for bad in ("00000000", "0000002A", "2a"):
                self.rejected([row.replace(TOKEN, bad) for row in rows], mode)
        rows = transcript("damage")
        self.rejected(rows[:-1] + [rows[-1].replace("invalid-record", "wrong-cause")], "damage")
        self.rejected(rows[:-1] + ["WAKE idle"], "damage")

    def test_schedule_and_clocks(self):
        for index, before, after in (
            (4, "timer_bit=16", "timer_bit=8"), (5, "causes=16", "causes=0"),
            (9, "causes=16", "causes=17"), (6, "request_us=500000", "request_us=50000"),
            (5, "elapsed_us=99100", "elapsed_us=10000"), (8, "elapsed_us=590100", "elapsed_us=2000000"),
            (9, "elapsed_us=1590200", "elapsed_us=120000"),
            (6, "uptime_us=2510000", "uptime_us=2509949"),  # One µs short of the observed interval.
            (10, "uptime_us=4600", "uptime_us=3510100"),
            (11, "stack=3156", "stack=0"), (11, "stack=3156", "stack=4097"),
        ):
            rows = transcript("run")
            self.assertIn(before, rows[index])
            rows[index] = rows[index].replace(before, after)
            self.rejected(rows, "run")


class Runner(unittest.TestCase):
    def invoke(self, mode, responses):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "capture.txt"
            replies = [subprocess.CompletedProcess([], 0, "\n".join(rows) + "\n") for rows in responses]
            with patch.dict(run.os.environ, BOARD_ID="01" * 8, USB_HOST="fixture"), \
                    patch.object(sys, "argv", ["run.py", "sense", mode, str(output)]), \
                    patch("run.bench.image", return_value=({"elf": ELF}, None)), \
                    patch("run.secrets.randbelow", return_value=int(TOKEN, 16) - 1), \
                    patch("run.time.sleep"), patch("run.subprocess.run", side_effect=replies) as usb, \
                    contextlib.redirect_stdout(io.StringIO()):
                run.main()
            calls = [c.args[0] for c in usb.call_args_list]
            self.assertIn("--reset", calls[0])
            self.assertEqual([c[c.index("--send") + 1] for c in calls[1:]],
                             [f"{mode.upper()} {TOKEN}", "SHOW"])
            self.assertTrue(all("--reset" not in c for c in calls[1:]))
            self.assertEqual(output.read_text().splitlines(), transcript(mode))

    def test_read_again_never_resets_or_rearms(self):
        rows = transcript("run")
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "partial"
            old.write_text("\n".join(rows[:5]) + "\n")
            output = Path(folder) / "retrieved"
            with patch.dict(run.os.environ, BOARD_ID="01" * 8, USB_HOST="fixture"), \
                    patch.object(sys, "argv", ["run.py", "sense", "run", str(output), "--retrieve", str(old)]), \
                    patch("run.bench.image", return_value=({"elf": ELF}, None)), \
                    patch("run.subprocess.run") as usb, contextlib.redirect_stdout(io.StringIO()):
                usb.return_value = subprocess.CompletedProcess([], 0, "\n".join(rows[3:]))
                run.main()
                usb.assert_called_once()
                argv = usb.call_args.args[0]
                self.assertNotIn("--reset", argv)
                self.assertEqual(argv[argv.index("--send") + 1], "SHOW")
                self.assertEqual(output.read_text().splitlines(), rows)
                self.assertEqual(old.read_text().splitlines(), rows[:5])

    def test_command_sequence(self):
        for mode in ("damage", "run"):
            rows = transcript(mode)
            self.invoke(mode, [["private", "entry 0x1", *rows[:2]], rows[2:3], rows[3:]])

    def test_fail_before_arming_or_after_unexpected_reply(self):
        rows = transcript("run")
        boot = ["entry 0x1", *rows[:2]]
        for responses in ([rows[:2]], [["entry 0x2", *boot]], [boot[:-1]],
                          [boot, ["WAKE armed RUN 0000002b"]], [boot, ["WAKE rejected"]],
                          [boot, rows[2:3], ["WAKE rejected", *rows[3:]]]):
            with self.assertRaises(ValueError):
                self.invoke("run", responses)


if __name__ == "__main__":
    unittest.main()
