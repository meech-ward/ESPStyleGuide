"""Keep all USB and radio operations mocked on the host."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import run


class Runner(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.board = run.Board("sense", "0" * 16, "esp32s3", "ab" * 32)
        self.ready = f"PAIR ready chip=esp32s3 hz=907800000 dbm=-9 elf={self.board.elf}"
        self.env = patch.dict(run.os.environ, {"USB_HOST": "fixture"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_private_boot_lines_and_exact_elf(self):
        with patch("run.subprocess.run") as spawn:
            for rows in ([self.ready], ["entry 0x1", self.ready.replace("ab", "cd")],
                         ["entry 0x1", self.ready, "entry 0x2", self.ready],
                         ["entry 0x1", self.ready, "PAIR rejected"]):
                spawn.return_value = subprocess.CompletedProcess([], 0, "\n".join(rows))
                with self.assertRaises(ValueError):
                    run.reset(self.board, self.folder)
            self.assertFalse(list(self.folder.iterdir()))
            spawn.return_value = subprocess.CompletedProcess([], 0, "private\nentry 0x1\n" + self.ready)
            run.reset(self.board, self.folder)
            self.assertEqual((self.folder / "esp32s3.txt").read_text(), self.ready + "\n")

    def test_check_uses_the_pair_replay_and_never_transmits(self):
        other = run.Board("c6", "1" * 16, "esp32c6", "cd" * 32)
        args = ["run.py", "check", str(self.folder / "out")]

        def check(board, folder, line):
            self.assertEqual(line, "CHECK")
            ready = self.ready.replace(self.board.chip, board.chip).replace(self.board.elf, board.elf)
            return [ready, "PAIR check ms=306 packet=0", "PAIR end stack=3188"]

        with patch.object(sys, "argv", args), patch("run.select", side_effect=[self.board, other]), \
                patch("run.reset"), patch("run.command", side_effect=check) as cmd, \
                contextlib.redirect_stdout(io.StringIO()):
            run.main()
            self.assertEqual(cmd.call_count, 2)

    def test_invalid_cli_never_reaches_usb(self):
        with patch("run.select") as select, contextlib.redirect_stderr(io.StringIO()):
            for args in (["normal", "--sender", "s3"], ["drop", "--us-antennas"],
                         ["mismatch"], ["check", "--us-antennas"]):
                with patch.object(sys, "argv", ["run.py", args[0], "out", *args[1:]]):
                    with self.assertRaises(SystemExit):
                        run.main()
            select.assert_not_called()

    def test_unverified_peer_stops_both_commands(self):
        other = run.Board("c6", "1" * 16, "esp32c6", "cd" * 32)
        args = ["run.py", "normal", str(self.folder / "out"), "--sender", "s3", "--us-antennas"]
        with patch.object(sys, "argv", args), patch("run.select", side_effect=[self.board, other]), \
                patch("run.reset", side_effect=ValueError("Wrong firmware")), patch("run.command") as cmd:
            with self.assertRaises(ValueError):
                run.main()
            cmd.assert_not_called()


if __name__ == "__main__":
    unittest.main()
