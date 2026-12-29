import unittest

from replay import verify


ELF = "ab" * 32


def capture():
    rows = [f"NAP begin chip=esp32s3 carrier=b2b elf={ELF}"]
    for step in range(1, 13):
        warm = step % 2 == 1
        mode = "warm" if warm else "cold"
        before = 1 if step % 4 in (1, 2) else 0
        after = before if warm else 0
        rows.append(f"NAP step={step} mode={mode} before={before} busy=11 "
                    f"ready_us={800 + step} status=22 after={after}")
    return rows + ["NAP end standby=rc type=1 stack=3344"]


class Replay(unittest.TestCase):
    def test_each_carrier_preserves_the_timing_order(self):
        rows = capture()
        expected = ([801, 803, 805, 807, 809, 811], [802, 804, 806, 808, 810, 812])
        self.assertEqual(verify(rows, "s3-b2b", ELF), expected)
        rows[0] = f"NAP begin chip=esp32c6 carrier=header elf={ELF}"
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

    def test_reject_every_drop_duplicate_and_adjacent_swap(self):
        rows = capture()
        for i in range(len(rows)):
            for missing_or_extra in (rows[:i] + rows[i + 1:], rows[:i + 1] + rows[i:]):
                with self.assertRaises(ValueError):
                    verify(missing_or_extra, "s3-b2b", ELF)
            if i:
                swapped = rows.copy()
                swapped[i - 1], swapped[i] = swapped[i], swapped[i - 1]
                with self.assertRaises(ValueError):
                    verify(swapped, "s3-b2b", ELF)

    def test_wrong_observation_despite_successful_end(self):
        for index, old, new in (
            (1, "step=1", "step=5"), (1, "warm", "cold"), (2, "before=1", "before=0"),
            (1, "after=1", "after=0"), (2, "after=0", "after=1"), (3, "after=0", "after=1"),
            (4, "busy=11", "busy=10"), (8, "busy=11", "busy=01"), (10, "status=22", "status=2a"),
            (11, "status=22", "status=24"), (12, "NAP", "NAP failed"), (12, "after=0", "after=0 extra"),
        ):
            with self.subTest(index=index, change=new):
                rows = capture()
                rows[index] = rows[index].replace(old, new)
                with self.assertRaises(ValueError):
                    verify(rows, "s3-b2b", ELF)

    def test_numeric_boundaries_and_restoration(self):
        for n, stack in ((1, 1), (100000, 4096)):
            rows = capture()
            rows[1] = rows[1].replace("801", str(n))
            rows[-1] = rows[-1].replace("3344", str(stack))
            self.assertEqual(verify(rows, "s3-b2b", ELF)[0][0], n)
        for index, old, new in (
            (1, "801", "0"), (1, "801", "100001"), (1, "801", "-1"), (1, "801", "0801"),
            (-1, "3344", "0"), (-1, "3344", "4097"), (-1, "rc", "xtal"), (-1, "type=1", "type=0"),
        ):
            rows = capture()
            rows[index] = rows[index].replace(old, new)
            with self.assertRaises(ValueError):
                verify(rows, "s3-b2b", ELF)


if __name__ == "__main__":
    unittest.main()
