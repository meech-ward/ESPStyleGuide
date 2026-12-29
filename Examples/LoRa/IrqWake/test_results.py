"""Summarize all four boots. Each SHOW response is a single observation."""
from pathlib import Path
import unittest

from replay import verify

ROOT = Path(__file__).resolve().parent


class Results(unittest.TestCase):
    def test_hardware(self):
        manifest = (ROOT / "images.sha256").read_text().splitlines()
        for carrier, chip, boots in (("s3-b2b", "esp32s3", 3), ("c6-header", "esp32c6", 1)):
            elf, = [r.split()[0] for r in manifest if r.endswith(f" .build/{carrier}/{chip}/wio_irq.elf")]
            paths = sorted((ROOT / "results").glob(f"{carrier}-*.txt"))
            self.assertEqual(len(paths), boots)
            rows = [p.read_text(encoding="ascii").splitlines() for p in paths]
            self.assertEqual(len(set(tuple(r) for r in rows)), boots)
            times = [us for r in rows for us in verify(r, carrier, elf)]
            for i, label in enumerate(("gpio150", "timer", "gpio300", "pending")):
                group = times[i::4]
                print(f"{carrier} {label} count={len(group)} us={min(group)}..{max(group)}")


if __name__ == "__main__":
    unittest.main()
