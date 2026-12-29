"""Exercise the USB safety checks on the host, with no device access."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import run
import refusal


class Runner(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "phase.txt"
        self.board = run.Board("sense", "0" * 16, "esp32s3", "ab" * 32)
        self.ready = f"RCP ready chip=esp32s3 elf={self.board.elf}"
        env = patch.dict(run.os.environ, {"USB_HOST": "fixture"})
        env.start()
        self.addCleanup(env.stop)

    @patch("run.subprocess.run")
    def test_requires_one_boot_and_known_image(self, spawn):
        for rows in ([self.ready], ["entry 0x1", self.ready.replace("ab", "cd")],
                     ["entry 0x1", self.ready, "entry 0x2", self.ready],
                     ["entry 0x1", self.ready, "RCP rejected"]):
            spawn.return_value = subprocess.CompletedProcess([], 0, "\n".join(rows))
            with self.assertRaises(ValueError):
                run.reset(self.board, self.path)
        self.assertFalse(self.path.exists())
        spawn.return_value = subprocess.CompletedProcess([], 0, "private\nentry 0x1\n" + self.ready)
        run.reset(self.board, self.path)
        self.assertEqual(self.path.read_text(), self.ready + "\n")

    @patch("run.subprocess.Popen")
    def test_restart_must_be_observed(self, spawn):
        process = spawn.return_value.__enter__.return_value
        process.returncode = 0
        cut = "RCP cut after=commit id=4\n"
        for tail in ("", "RCP ready\n", "RCP failed stage=open sdk=1\n",
                     "RCP restarted reason=unknown\n"):
            process.stdout = [cut, "private\n", tail]
            with self.assertRaises(ValueError):
                run.command(self.board, self.path, "RX CUT 00000001")
        self.path.unlink()
        process.stdout = [cut, "private\n", "RCP restarted reason=software\n"]
        self.assertTrue(run.command(self.board, self.path, "RX CUT 00000001"))
        self.assertEqual(self.path.read_text(), cut)

    def test_invalid_options_never_reach_usb(self):
        with patch("run.select") as select, contextlib.redirect_stderr(io.StringIO()):
            for args in (["--sender", "s3", "--source", "gap"],
                         ["--sender", "s3", "--us-antennas"],
                         ["--us-antennas", "--source", "live"],
                         ["--us-antennas", "--sender", "c6", "--source", "gap", "--capture", "x"]):
                with patch.object(sys, "argv", ["run.py", "rx", "out", *args]):
                    with self.assertRaises(SystemExit):
                        run.main()
            select.assert_not_called()

    def test_inspection_compares_persistent_state_and_bounds_each_stack_sample(self):
        expected = ["RCP state last=8 sum=6", "RCP end stack=2452"]
        self.assertTrue(refusal.matches([expected[0], "RCP end stack=2564"], expected))
        for rows in ([], expected[:-1], [expected[0], "RCP end stack=0"],
                     [expected[0], "RCP end stack=4097"], ["RCP state last=8 sum=5", expected[1]],
                     ["RCP state last=7 sum=6", expected[1]]):
            self.assertFalse(refusal.matches(rows, expected))

    def test_both_boards_must_pass_preflight(self):
        other = run.Board("c6", "1" * 16, "esp32c6", "cd" * 32)
        with run.ThreadPoolExecutor(2) as pool, patch("run.command") as command, \
                patch("run.reset", side_effect=[None, ValueError("unexpected firmware")]):
            with self.assertRaises(ValueError):
                run.phase(pool, self.path.parent, "first", "clean", self.board, other,
                          "ab120000", "00000000")
            command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
