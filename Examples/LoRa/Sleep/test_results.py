"""Summarize complete board traces separately from missing USB rows."""
from pathlib import Path
from statistics import median
import unittest

from replay import verify


class Radio(unittest.TestCase):
    def test_s3(self):
        self.check_carrier("s3-b2b", "esp32s3")

    def test_c6(self):
        self.check_carrier("c6-header", "esp32c6")

    def check_carrier(self, carrier, chip):
        root = Path(__file__).resolve().parent
        manifest = (root / "images.sha256").read_text().splitlines()
        elf, = [r.split()[0] for r in manifest if r.endswith(f" .build/{carrier}/{chip}/wio_sleep.elf")]
        warm, cold = [], []
        files = set()
        for number in range(1, 4):
            rows = (root / "results" / f"{carrier}-{number}.txt").read_text().splitlines()
            self.assertNotIn(tuple(rows), files)
            files.add(tuple(rows))
            w, c = verify(rows, carrier, elf)
            warm.extend(w)
            cold.extend(c)
        for mode, times in (("warm", warm), ("cold", cold)):
            print(f"{carrier} {mode} count={len(times)} ready_us={min(times)}/{median(times):g}/{max(times)}")
        if carrier != "s3-b2b":
            return
        partial = (root / "results/s3-truncated.txt").read_text().splitlines()
        self.assertTrue(partial[-1].startswith("NAP end "))
        with self.assertRaises(ValueError):
            verify(partial, "s3-b2b", elf)


if __name__ == "__main__":
    unittest.main()
