"""Check the instrumented C6 trial against values reported in the example."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest

import receipt


class ReceiptTest(unittest.TestCase):
    path = Path(__file__).with_name("results-receipt.txt")
    lines = path.read_text().splitlines()

    def test_logged_trial(self):
        self.assertEqual(self.lines[0], "FLASH verified elf="
                         "cc3d134f99b2287d9a1754156c8b75f0c1bb0f86213c70de1a8615b4080033a5")
        output = StringIO()
        with redirect_stdout(output), self.path.open() as stream:
            receipt.replay(stream)
        self.assertEqual(output.getvalue().splitlines(), [
            "Nonzero writes 1771, missed ticks 29, released.",
            "Round trips >=250 ms 5, max 1210.36 ms.",
            "Receipt gaps >=250 ms 5, max 1300 ms.",
            "Expiries 5 before writes [22, 86, 680, 977, 1275]."])
        rows = [list(map(int, row.split(","))) for row in self.lines[3:-1]]
        late = [(row[0], row[4] - prev[4]) for prev, row in zip(rows, rows[1:])
                if row[3] - row[2] >= 250_000]
        self.assertEqual(late, [(21, 100), (85, 125), (678, 176), (976, 111), (1274, 98)])

    def test_damage(self):
        for column, value in [(0, 20), (1, 19), (2, 0), (3, 0), (4, 0),
                              (5, 1), (6, 0), (7, 1)]:
            lines = self.lines.copy()
            values = lines[23].split(",")
            values[column] = str(value)
            lines[23] = ",".join(values)
            with self.subTest(column=column), self.assertRaises(RuntimeError):
                receipt.replay(StringIO("\n".join(lines)))


if __name__ == "__main__":
    unittest.main()
