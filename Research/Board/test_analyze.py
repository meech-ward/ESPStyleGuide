"""Regression tests for the public recordings. No serial driver required."""
from pathlib import Path
import unittest

from analyze import Transcript


ROOT = Path(__file__).resolve().parent


class Replay(unittest.TestCase):
    def test_reference_runs(self):
        for profile in ("size", "selective", "speed"):
            with self.subTest(profile=profile):
                text = (ROOT / f"results-{profile}.txt").read_text(encoding="ascii")
                parsed = Transcript(text).read()
                self.assertEqual(parsed.profile, profile)
                self.assertEqual(parsed.runs, 3)
                self.assertEqual(parsed.prepared, profile == "size")
                self.assertTrue(parsed.restarted)
                self.assertEqual(len(parsed.times), 16)
                self.assertEqual({len(samples) for samples in parsed.times.values()}, {36})

    def test_reject_corruption(self):
        text = (ROOT / "results-size.txt").read_text(encoding="ascii")
        for original, replacement in (
            ("mismatch=4354", "mismatch=0"),
            ("reset=3 ", "reset=11 "),
            ("persisted value=173", "persisted value=0"),
            ("open trial=1 ", "open trial=2 "),
            ("samples=24576", "samples=24575"),
            ("digest=3694198213", "digest=1"),
            ("tail=6 refused=6", "tail=0 refused=0"),
            ("idle=1", "idle=0"),
            ("END PASS", "END FAIL"),
            ("END PASS\n", ""),
        ):
            with self.subTest(field=original):
                self.assertIn(original, text)
                with self.assertRaises(ValueError):
                    Transcript(text.replace(original, replacement, 1)).read()


if __name__ == "__main__":
    unittest.main()
