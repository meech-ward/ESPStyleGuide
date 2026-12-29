"""Synthetic IRQ transcripts for checking the parser without a radio."""
import unittest

from replay import verify


ELF = "ab" * 32


def capture():
    rows = [f"IRQ begin chip=esp32s3 carrier=b2b elf={ELF}"]
    for first in (1, 5, 9):
        rows.extend([
            f"IRQ step={first} route=on rx_ms=150 cause=gpio elapsed_us=156000 dio=1 irq=0200 clear=0",
            f"IRQ step={first + 1} route=off rx_ms=150 cause=timer elapsed_us=500050 dio=0 irq=0200 clear=0",
            f"IRQ step={first + 2} route=on rx_ms=300 cause=gpio elapsed_us=306000 dio=1 irq=0200 clear=0",
            f"IRQ step={first + 3} route=on rx_ms=150 cause=pending elapsed_us=0 dio=1 irq=0200 clear=0",
        ])
    return rows + ["IRQ end standby=rc stack=3456"]


class Replay(unittest.TestCase):
    def test_both_carriers_keep_the_sequence_including_skipped_sleep(self):
        rows = capture()
        rows[9] = rows[9].replace("156000", "155972")
        expected = [156000, 500050, 306000, 0] * 2 + [155972, 500050, 306000, 0]
        self.assertEqual(verify(rows, "s3-b2b", ELF), expected)
        rows[0] = f"IRQ begin chip=esp32c6 carrier=header elf={ELF}"
        self.assertEqual(verify(rows, "c6-header", ELF), expected)

    def test_identity(self):
        for carrier, elf in (("unknown", ELF), ("c6-header", ELF), ("s3-b2b", "cd" * 32)):
            with self.assertRaises(ValueError):
                verify(capture(), carrier, elf)
        for bad in (ELF[:-1], ELF.upper(), "x" * 64):
            rows = capture()
            rows[0] = rows[0].replace(ELF, bad)
            with self.assertRaises(ValueError):
                verify(rows, "s3-b2b", bad)

    def test_drop_duplicate_swap_and_reset(self):
        rows = capture()
        for i in range(len(rows)):
            for broken in (rows[:i] + rows[i + 1:], rows[:i + 1] + rows[i:], rows[:i + 1] + rows):
                with self.assertRaises(ValueError):
                    verify(broken, "s3-b2b", ELF)
            if i:
                swapped = rows.copy()
                swapped[i - 1], swapped[i] = swapped[i], swapped[i - 1]
                with self.assertRaises(ValueError):
                    verify(swapped, "s3-b2b", ELF)

    def test_contradictory_observations_and_bad_numbers(self):
        for index, old, new in (
            (1, "step=1", "step=5"), (1, "route=on", "route=off"), (2, "route=off", "route=on"),
            (1, "gpio", "timer"), (2, "timer", "gpio"), (3, "rx_ms=300", "rx_ms=150"),
            (4, "pending", "gpio"), (5, "dio=1", "dio=0"), (6, "dio=0", "dio=1"),
            (7, "irq=0200", "irq=0202"), (8, "clear=0", "clear=1"), (10, "irq=0200", "irq=0000"),
            (9, "156000", "0"), (10, "500050", "0500050"), (11, "306000", "-306000"),
            (12, "elapsed_us=0", "elapsed_us=1"), (12, "elapsed_us=0", "elapsed_us=00"),
            (12, "clear=0", "clear=0 extra"), (-1, "rc", "xtal"), (-1, "3456", "0"), (-1, "3456", "4097"),
        ):
            with self.subTest(index=index, change=new):
                rows = capture()
                self.assertIn(old, rows[index])
                rows[index] = rows[index].replace(old, new)
                with self.assertRaises(ValueError):
                    verify(rows, "s3-b2b", ELF)

    def test_inclusive_time_and_stack_limits(self):
        for step, old, low, high in ((1, "156000", 120000, 230000), (2, "500050", 450000, 550000),
                                      (3, "306000", 270000, 380000)):
            for elapsed, stack in ((low, 1), (high, 4096), (low - 1, 1), (high + 1, 4096)):
                with self.subTest(step=step, elapsed=elapsed):
                    rows = capture()
                    rows[step] = rows[step].replace(old, str(elapsed))
                    rows[-1] = rows[-1].replace("3456", str(stack))
                    if elapsed in (low, high):
                        self.assertEqual(verify(rows, "s3-b2b", ELF)[step - 1], elapsed)
                    else:
                        with self.assertRaises(ValueError):
                            verify(rows, "s3-b2b", ELF)


if __name__ == "__main__":
    unittest.main()
