"""Change one observation while leaving a plausible BLE transcript."""
from pathlib import Path
import unittest

from ble import bracketed, check_reconnect, compare_edits
from report import central


class BLE(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / "mixed"
        cls.monitor = (folder / "monitor.txt").read_text().splitlines()
        cls.console = (folder / "console.txt").read_text()

    def test_edited_outcomes(self):
        compare_edits(self.monitor, self.console.splitlines())
        for original, changed in [("att=129", "att=0"), ("armed=0", "armed=1"),
                                  ("warning=pending", "warning=active"),
                                  ("SET ppm=1150", "SET ppm=1100")]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                compare_edits(self.monitor, self.console.replace(original, changed, 1).splitlines())

    def test_read_window(self):
        observations = bracketed(self.monitor, self.console.splitlines())
        self.assertEqual(observations["reads"], 61)
        start, sep, rest = self.console.partition("BEFORE seq=17\n")
        for altered in (rest.replace("ppm=601", "ppm=602", 1), rest.replace("AFTER seq=17", "AFTER seq=16", 1)):
            with self.assertRaises(ValueError):
                bracketed(self.monitor, (start + sep + altered).splitlines())

    def test_refusal_before_and_after_reconnect(self):
        check_reconnect(self.console.splitlines())
        for original, changed in [("stage=offline", "stage=read"), ("SET needs=READ", "END PASS"),
                                  ("armed=0", "armed=1"), ("linked=0", "linked=1"),
                                  ("limit=1000", "limit=1500"), ("COMMAND READ", "COMMAND ID")]:
            with self.subTest(original=original), self.assertRaises(ValueError):
                check_reconnect(self.console.replace(original, changed).splitlines())

    def test_wrong_boot(self):
        with self.assertRaises(ValueError):
            central(self.console.splitlines(), "1000000000000001")


if __name__ == "__main__":
    unittest.main()
