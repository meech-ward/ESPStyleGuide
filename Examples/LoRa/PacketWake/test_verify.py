"""Use the Pair fixtures and mocked USB calls. No radio is needed."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import capture
from verify import pair, read, verify
from test_replay import CASES, C6, S3  # Pair's original synthetic captures


def trial(mode):
    sent, received = CASES[mode]
    run = received[1].split()[-1]
    rows = received[:2] + [f"WAKE report run={run} rf=active"]
    actions = received[2:-2] if mode != "mismatch" else ["WAKE ignored seq=1"] * 3
    for index, action in enumerate(actions, 1):
        rows.extend([f"WAKE event={index} irq=0002 elapsed_us={index * 100000}", action])
    rows.extend([f"WAKE event={len(actions) + 1} irq=0200 elapsed_us=1200000", *received[-2:]])
    return sent, rows


class Verify(unittest.TestCase):
    def test_switch_control_is_bound_to_the_command(self):
        tx, rx = trial("normal")
        rx[1] = rx[1].replace("begin LISTEN", "begin AUTO LISTEN")
        with self.assertRaises(ValueError):
            verify("auto", tx, rx, C6, S3)
        rx[2] = rx[2].replace("rf=active", "rf=auto")
        self.assertEqual(len(verify("auto", tx, rx, C6, S3)), 9)
        with self.assertRaises(ValueError):
            verify("normal", tx, rx, C6, S3)

    def test_each_mode_and_direction(self):
        for mode, count in (("normal", 8), ("drop", 9), ("mismatch", 3)):
            tx, rx = trial(mode)
            expected = [100000 * n for n in range(1, count + 1)] + [1200000]
            self.assertEqual(verify(mode, tx, rx, C6, S3), expected)
            with self.assertRaises(ValueError):
                verify(mode, [rx[0], *tx[1:]], [tx[0], *rx[1:]], S3, C6)
            with self.assertRaises(ValueError):
                verify(mode, tx, rx, C6, "ff" * 32)
            for other in CASES.keys() - {mode}:
                with self.assertRaises(ValueError):
                    verify(other, tx, rx, C6, S3)

    def test_all_rows_required_once_in_order(self):
        for mode in CASES:
            logs = trial(mode)
            for side, rows in enumerate(logs):
                for i, row in enumerate(rows):
                    for edit in ([], [row, row], [rows[0]] if i else ["entry 0x1"]):
                        changed = list(logs)
                        changed[side] = rows[:i] + edit + rows[i + 1:]
                        with self.subTest(mode=mode, side=side, row=i), self.assertRaises(ValueError):
                            verify(mode, *changed, C6, S3)
                    if i:
                        changed[side] = rows[:i - 1] + [row, rows[i - 1]] + rows[i + 1:]
                        with self.assertRaises(ValueError):
                            verify(mode, *changed, C6, S3)

    def test_contradictions_and_impossible_times(self):
        for mode, before, after in (
            ("normal", "event=2", "event=3"), ("normal", "irq=0002", "irq=0200"),
            ("normal", "irq=0200", "irq=0002"), ("normal", "elapsed_us=100000", "elapsed_us=5000001"),
            ("drop", "elapsed_us=200000", "elapsed_us=1500001"), ("drop", "irq=0002", "irq=0042"),
            ("normal", "elapsed_us=100000", "elapsed_us=0"), ("normal", "elapsed_us=200000", "elapsed_us=01"),
            ("drop", "1200000", "1099999"), ("mismatch", "1200000", "1300001"),
            ("normal", "run=00aabbee", "run=00aabbef"), ("mismatch", "run=00aabbef", "run=00aabbee"),
            ("mismatch", "ignored seq=1", "ignored seq=2"), ("drop", "repeat seq", "deliver seq"),
            ("drop", "reply=0", "reply=1"), ("normal", "total=8", "total=7"),
        ):
            tx, rx = trial(mode)
            changed = [row.replace(before, after) for row in rx]
            self.assertNotEqual(rx, changed)
            with self.subTest(mode=mode, edit=after), self.assertRaises(ValueError):
                verify(mode, tx, changed, C6, S3)

    def test_boundaries(self):
        tx, rx = trial("normal")
        for first, second, timeout in ((1, 1, 1100000), (5000000, 1500000, 1300000)):
            changed = rx.copy()
            changed[3] = changed[3].replace("100000", str(first))
            changed[5] = changed[5].replace("200000", str(second))
            changed[-3] = changed[-3].replace("1200000", str(timeout))
            times = verify("normal", tx, changed, C6, S3)
            self.assertEqual((times[0], times[1], times[-1]), (first, second, timeout))


class Capture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "run"
        self.c6 = pair.Board("c6", "0" * 16, "esp32c6", C6)
        self.s3 = pair.Board("sense", "1" * 16, "esp32s3", S3)
        self.args = ["capture.py", "normal", str(self.folder), "--us-antennas"]
        self.env = patch.dict(capture.os.environ, {"USB_HOST": "fixture"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_explicit_flag_and_distinct_boards_before_usb(self):
        with patch.object(sys, "argv", self.args[:-1]), patch.object(capture, "boards") as select, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            capture.main()
        select.assert_not_called()
        for tag in (self.c6.tag, "broken"):
            with patch.dict(capture.os.environ, {"WIO_S3_ID": tag}), \
                    patch.object(pair, "select", return_value=self.c6), self.assertRaises(ValueError):
                capture.boards()

    def test_no_send_after_wrong_echo(self):
        with patch.object(sys, "argv", self.args), patch.object(capture, "boards", return_value=(self.c6, self.s3)), \
                patch.object(pair, "reset"), patch.object(pair, "command") as cmd, \
                patch.object(capture, "console", return_value=(True, ["PAIR begin DROP 12345678"])), \
                self.assertRaises(ValueError):
            capture.main()
        cmd.assert_not_called()

    def test_partial_rows_do_not_splice_or_retry_forever(self):
        tx, rx = trial("normal")
        self.folder.mkdir()
        path = self.folder / "esp32s3.txt"
        path.write_text("\n".join(rx[:2]) + "\n")
        truncated = [row.replace("irq=0002", "irq=00") for row in rx[2:]]
        with patch.object(capture, "console", return_value=(True, truncated)) as ask:
            with self.assertRaisesRegex(ValueError, "three SHOW"):
                capture.show(self.s3, self.folder, "normal", C6, tx)
        self.assertEqual(ask.call_count, 3)
        self.assertEqual(read(path), rx[:2])
        for i in range(1, 4):
            self.assertEqual(read(self.folder / f"show-{i}.txt"), truncated)

    def test_retry_show_only_and_keep_failed_attempts_separate(self):
        for mode in CASES:
            folder = self.folder / mode
            args = ["capture.py", mode, str(folder), "--us-antennas"]
            tx, rx = trial(mode)
            token = int(tx[1].split()[-1], 16)
            replies = [f"entry 0x1\n{tx[0]}", f"entry 0x2\n{rx[0]}", rx[1],
                       "\n".join(rx[2:5] + rx[6:]), "\n".join(rx[5:]), "\n".join(rx[2:])]
            results = [subprocess.CompletedProcess([], 0, r + "\n") for r in replies]
            with patch.object(sys, "argv", args), patch.object(capture, "boards", return_value=(self.c6, self.s3)), \
                    patch.object(capture.secrets, "randbelow", return_value=token - 1), \
                    patch.object(subprocess, "run", side_effect=results) as console, \
                    patch.object(pair, "command", return_value=tx) as send, \
                    patch.object(capture.time, "sleep") as pause, contextlib.redirect_stdout(io.StringIO()):
                capture.main()
            send.assert_called_once_with(self.c6, folder, tx[1].removeprefix("PAIR begin "))
            self.assertEqual([c.args[0] for c in pause.call_args_list], [0.55, 5])
            commands = [c.args[0] for c in console.call_args_list[2:]]
            self.assertEqual([c[c.index("--send") + 1] for c in commands], [
                rx[1].removeprefix("PAIR begin "), "SHOW", "SHOW", "SHOW"])
            self.assertEqual(read(folder / "esp32s3.txt"), rx)
            self.assertEqual(read(folder / "show-1.txt"), rx[2:5] + rx[6:])
            self.assertEqual(read(folder / "show-2.txt"), rx[5:])


if __name__ == "__main__":
    unittest.main()
