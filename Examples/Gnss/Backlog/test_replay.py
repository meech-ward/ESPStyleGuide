"""Synthetic USB status rows. Hardware transcripts are recorded separately."""
import unittest

from replay import verify


ELF = "1" * 64
ROWS = [
    f"BACKLOG begin rx=44 baud=9600 timeout_ms=3000 elf={ELF}",
    "BACKLOG pause ring=2048 before=fix reports=3 initial_ms=2321 stalled_ms=5005 "
    "after=timeout buffered=2015 full=1 overflow=9 other=0",
    "BACKLOG recover ring=2048 reset=waiting state=no_fix reports=1 recovery_ms=410",
    "BACKLOG pause ring=8192 before=no_fix reports=3 initial_ms=3042 stalled_ms=5007 "
    "after=timeout buffered=3650 full=0 overflow=0 other=0",
    "BACKLOG recover ring=8192 reset=waiting state=estimated reports=1 recovery_ms=993",
    "BACKLOG end stack=2100",
]


class Capture(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(verify(ROWS, ELF), [(2015, 1, 9, 410), (3650, 0, 0, 993)])

    def test_different_volume(self):
        rows = ROWS.copy()
        rows[1] = rows[1].replace("2015 full=1 overflow=9", "1555 full=0 overflow=0")
        self.assertEqual(verify(rows, ELF)[0], (1555, 0, 0, 410))

    def test_identity_and_order(self):
        with self.assertRaises(ValueError):
            verify(ROWS, "f" * 64)
        for rows in [ROWS + [ROWS[0]], ROWS[:2] + ROWS,
                     ROWS[:1] + ROWS[3:5] + ROWS[1:3] + ROWS[-1:]]:
            with self.assertRaises(ValueError):
                verify(rows, ELF)
        for i in range(len(ROWS)):
            with self.assertRaises(ValueError):
                verify(ROWS[:i] + ROWS[i + 1:], ELF)

    def test_contradictions(self):
        for i, old, new in [
            (0, "timeout_ms=3000", "timeout_ms=6000"),
            (1, "reports=3", "reports=2"), (1, "5005", "2999"),
            (1, "after=timeout", "after=fix"), (1, "2015", "2049"),
            (1, "overflow=9", "overflow=96"), (1, "other=0", "other=1"),
            (2, "reset=waiting", "reset=fix"), (2, "reports=1", "reports=4"),
            (3, "3650", "0"), (3, "before=no_fix", "before=timeout"),
            (4, "993", "6000"), (4, "state=estimated", "state=waiting"),
            (5, "2100", "4097"),
        ]:
            with self.subTest(old=old, new=new):
                rows = ROWS.copy()
                rows[i] = rows[i].replace(old, new)
                with self.assertRaises(ValueError):
                    verify(rows, ELF)


if __name__ == "__main__":
    unittest.main()
