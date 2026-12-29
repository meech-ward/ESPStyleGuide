"""Recompute timer results. Keep USB failures separate from successful runs."""
from pathlib import Path
import unittest

from replay import verify


ROOT = Path(__file__).resolve().parent
INITIAL = ROOT / "initial"


def digest(root, profile, iram=False):
    chip = "esp32c6" if profile == "c6" else "esp32s3"
    target = f".build/{'iram/' if iram else ''}{profile}/{chip}/timer_wake.elf"
    lines = (root / "images.sha256").read_text(encoding="ascii").splitlines()
    elf, = [r.split()[0] for r in lines if r.split()[1] == target]
    return chip, elf


class Archive(unittest.TestCase):
    def test_complete(self):
        jobs = [
            (INITIAL, "sense", "run", f"sense-run-{i}.txt") for i in range(1, 4)
        ] + [
            (INITIAL, "plus", "run", "plus-run-1.txt"),
            (INITIAL, "sense", "damage", "sense-damage-1.txt"),
            (INITIAL, "plus", "damage", "plus-damage-1.txt"),
            (ROOT, "sense", "run", "sense-run.txt"),
            (ROOT, "sense", "reverse", "sense-reverse.txt"),
            (ROOT, "sense", "run", "iram-run.txt"),
            (ROOT, "sense", "reverse", "iram-reverse.txt"),
            (ROOT, "sense", "damage", "iram-damage.txt"),
        ]
        jobs.extend((ROOT, profile, mode, f"{profile}-{mode}.txt")
                    for profile in ("plus", "c6") for mode in ("run", "reverse", "damage"))
        seen = set()
        for root, profile, mode, name in jobs:
            rows = (root / "results" / name).read_text(encoding="ascii").splitlines()
            chip, elf = digest(root, profile, name.startswith("iram-"))
            run, light, deep = verify(rows, chip, elf, mode)
            self.assertNotIn(run, seen)
            seen.add(run)
            if light:
                plan = [100000, 500000, 1000000]
                if mode == "reverse":
                    plan.reverse()
                delta = [a - b for a, b in zip(light, plan)]
                excess = [a - b for a, b in zip(deep, [500000, 1500000, 3000000])]
                print(f"{name} light_delta_us={delta} deep_excess_us={excess}")
            else:
                print(f"{name} corrupt checkpoint stopped")

    def test_incomplete(self):
        rows = (INITIAL / "results/c6-incomplete.txt").read_text().splitlines()
        with self.assertRaises(ValueError):
            verify(rows, *digest(INITIAL, "c6"), "run")
        pilot = (INITIAL / "results/pilot.txt").read_text().splitlines()
        self.assertEqual(pilot[3], "WAKE rejected")
        with self.assertRaises(ValueError):
            verify(pilot, "esp32s3", pilot[0].split("elf=")[1], "run")
        partial = (ROOT / "results/truncated.txt").read_text().splitlines()
        self.assertTrue(partial[-1].startswith("WAKE end "))
        with self.assertRaises(ValueError):
            verify(partial, *digest(ROOT, "sense"), "run")
        complete = (ROOT / "results/sense-run.txt").read_text().splitlines()
        self.assertEqual(partial[:3], complete[:3])


if __name__ == "__main__":
    unittest.main()
