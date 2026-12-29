"""The display can log several redraws of one request, even while another waits."""
from pathlib import Path
import unittest

from timing import compare


class Timing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = (Path(__file__).parent / "pressure/panel.txt").read_text().splitlines()

    def test_complete_blocks(self):
        result = compare(self.rows)
        self.assertEqual((result["compared"], result["extra_polls"]), (272, 2))
        for option, successes, failures in (("1200", 130, 6), ("2000", 134, 2)):
            self.assertEqual(result[option]["success_ms"]["n"], successes)
            self.assertEqual(result[option]["failures"], {"OFFLINE": failures})
        self.assertEqual(result["2000"]["success_over_1200_ms"], 4)

    def test_dropped_and_repeated_polls(self):
        first = next(i for i, row in enumerate(self.rows) if row.startswith("POLL n=1 "))
        for replacement in ([], self.rows[first:first+1]*2):
            with self.assertRaisesRegex(ValueError, "missing or repeated poll|display preceded"):
                compare(self.rows[:first] + replacement + self.rows[first+1:])

    def test_wrong_timeout_and_wrong_outcome(self):
        for old, new in [("n=1 timeout_ms=1200", "n=1 timeout_ms=2000"),
                         ("result=OFFLINE", "result=ok")]:
            with self.assertRaisesRegex(ValueError, "unexpected timeout|unexpected view"):
                compare(row.replace(old, new) for row in self.rows)


if __name__ == "__main__":
    unittest.main()
