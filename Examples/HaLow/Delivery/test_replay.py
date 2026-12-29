"""Verify the actual two-ended captures, including the failure rows."""
import json
from pathlib import Path
import unittest

from replay import check


RESULTS = Path(__file__).with_name("results")
IMAGES = json.loads((RESULTS / "images.json").read_bytes())
CAPPED = json.loads((RESULTS / "scan-images.json").read_bytes())


class Captures(unittest.TestCase):
    def test_sessions(self):
        self.assertEqual(IMAGES["plus"], CAPPED["plus"])
        self.assertEqual(IMAGES["radio"], CAPPED["radio"])
        self.assertNotEqual(IMAGES["sense"]["elf"], CAPPED["sense"]["elf"])
        for name, outage, images in (
                ("clean", 0, IMAGES), ("faults", 15, IMAGES), ("minute", 60, IMAGES),
                ("capped", 60, CAPPED), ("capped2", 60, CAPPED), ("minute2", 60, IMAGES)):
            text = (RESULTS / f"{name}.txt").read_text(encoding="ascii")
            sends, _, recovery = check(text, images, outage)
            self.assertEqual(sends, 21 if outage else 16)
            self.assertEqual(recovery is None, not outage)
            lines = text.splitlines(keepends=True)
            for i, row in enumerate(lines):
                for replacement in ("", row + row, row + row.split()[0] + " station RESET\n"):
                    edited = "".join(lines[:i] + [replacement] + lines[i + 1:])
                    with self.subTest(name=name, line=i + 1, edit=replacement):
                        self.assertRaises(ValueError, check, edited, images, outage)

    def test_runner_cannot_open_out_of_order(self):
        rows = (RESULTS / "faults.txt").read_text().splitlines()
        # Move a command across the other board's checkpoint. Keep timestamps
        # monotonic and both boards' individual sequences intact.
        for marker in ("last=8 sum=196", "last=16 sum=840", "first=8 used=8"):
            i, = [n for n, line in enumerate(rows) if line.endswith(marker)]
            edited = rows.copy()
            t1, first = rows[i].split(" ", 1)
            t2, second = rows[i + 1].split(" ", 1)
            self.assertIn(" TEST ", second)
            edited[i:i + 2] = [t1 + " " + second, t2 + " " + first]
            self.assertRaises(ValueError, check, "\n".join(edited) + "\n", IMAGES, 15)

    def test_contradictions(self):
        text = (RESULTS / "faults.txt").read_text(encoding="ascii")
        for before, after in [
                ("blocked=1024", "blocked=1023"), ("first=6 used=8", "first=7 used=7"),
                ("last=4 sum=42", "last=3 sum=21"), ("last=16 sum=840", "last=16 sum=841"),
                ("LINK duplicate id=6", "LINK apply id=6"), ("attempt=3", "attempt=4"),
                ("LINK drained next=17", "LINK drained next=16"), ("first=17 used=0", "first=16 used=1"),
                ("sent=1", "sent=0"), ("TEST OPEN", "TEST SEED"), ("stack=6400", "stack=9999"),
                ("LINK hold id=8", "LINK hold id=7")]:
            self.assertIn(before, text)
            self.assertRaises(ValueError, check, text.replace(before, after, 1), IMAGES, 15)
        self.assertRaises(ValueError, check, text, CAPPED, 15)
        self.assertRaises(ValueError, check, text, IMAGES, 60)


if __name__ == "__main__":
    unittest.main()
