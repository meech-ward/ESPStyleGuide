"""Synthetic SLOT observations, including contradictory reports."""
import unittest

from replay import verify


ELF = "ab" * 32


def capture():
    return [
        f"SLOT begin margin_us=0 elf={ELF}",
        "SLOT step=1 target_ms=100 delay_ticks=0 first_us=99999 delta_us=-8445 "
        "retry_us=8445 retry_delta_us=31 result=ready",
        "SLOT step=2 target_ms=500 delay_ticks=0 first_us=500000 delta_us=-64 "
        "retry_us=0 retry_delta_us=0 result=short",
        "SLOT step=3 target_ms=1000 delay_ticks=0 first_us=999998 delta_us=35 "
        "retry_us=0 retry_delta_us=0 result=ready",
        "SLOT step=4 target_ms=100 delay_ticks=2 first_us=99998 delta_us=14523 "
        "retry_us=0 retry_delta_us=0 result=late",
        "SLOT end stack=3156",
    ]


class Replay(unittest.TestCase):
    def test_identity_and_structure(self):
        rows = capture()
        self.assertEqual(verify(rows, ELF), ["ready", "short", "ready", "late"])
        with self.assertRaises(ValueError):
            verify(rows, "ef" * 32)
        for bad in (ELF.upper(), ELF[:-1], "z" * 64):
            with self.assertRaises(ValueError):
                verify([f"SLOT begin margin_us=0 elf={bad}"] + rows[1:], bad)
        for i in range(len(rows)):
            with self.assertRaises(ValueError):
                verify(rows[:i] + rows[i + 1:], ELF)
            with self.assertRaises(ValueError):
                verify(rows[:i + 1] + rows[i:], ELF)
            if i:
                swapped = rows.copy()
                swapped[i - 1], swapped[i] = swapped[i], swapped[i - 1]
                with self.assertRaises(ValueError):
                    verify(swapped, ELF)

    def test_retry_target_does_not_shift_the_deadline(self):
        rows = capture()
        rows[0] = rows[0].replace("margin_us=0", "margin_us=1000")
        with self.assertRaises(ValueError):
            verify(rows, ELF, 1000)
        rows[1] = rows[1].replace("retry_us=8445", "retry_us=9445")
        self.assertEqual(verify(rows, ELF, 1000)[0], "ready")
        with self.assertRaises(ValueError):
            verify(rows, ELF)
        rows[1] = rows[1].replace("31 result=ready", "2000 result=late")
        self.assertEqual(verify(rows, ELF, 1000)[0], "late")
        rows[1] = rows[1].replace("2000 result=late", "-8445 result=early")
        with self.assertRaises(ValueError):
            verify(rows, ELF, 1000)

    def test_boundaries_and_wrong_results(self):
        for delta, retry, last, result in (
            (-1000, 1000, -1, "early"), (-1000, 1000, 0, "ready"),
            (-1000, 1000, 1999, "ready"), (-1000, 1000, 2000, "late"),
            (-999, 0, 0, "short"), (-1, 0, 0, "short"), (0, 0, 0, "ready"),
            (1999, 0, 0, "ready"), (2000, 0, 0, "late"),
        ):
            rows = capture()
            prefix = (f"SLOT step=1 target_ms=100 delay_ticks=0 first_us=99000 delta_us={delta} "
                      f"retry_us={retry} retry_delta_us={last} result=")
            rows[1] = prefix + result
            self.assertEqual(verify(rows, ELF)[0], result)
            for other in {"ready", "early", "short", "late", "failed"} - {result}:
                rows[1] = prefix + other
                with self.assertRaises(ValueError):
                    verify(rows, ELF)

    def test_impossible_or_inconsistent_rows(self):
        for i, old, new in (
            (1, "step=1", "step=2"), (2, "target_ms=500", "target_ms=100"),
            (3, "delay_ticks=0", "delay_ticks=2"), (4, "delay_ticks=2", "delay_ticks=0"),
            (1, "first_us=99999", "first_us=0"), (1, "99999", "98999"), (1, "99999", "100001"),
            (1, "delta_us=-8445 retry_us=8445", "delta_us=-99999 retry_us=99999"),
            (1, "delta_us=-8445 retry_us=8445", "delta_us=-100000 retry_us=100000"),
            (1, "retry_us=8445", "retry_us=8444"),
            (1, "retry_us=8445", "retry_us=99999"), (1, "retry_us=8445", "retry_us=0"),
            (1, "31 result=ready", "-8445 result=early"), (1, "31 result=ready", "-8446 result=early"),
            (2, "retry_us=0", "retry_us=64"), (2, "retry_delta_us=0", "retry_delta_us=1"),
            (2, "-64", "-1000"), (2, "-64", "-0"), (3, "35", "+35"), (3, "35", "035"),
            (3, "35", str(2**63)), (3, "result=ready", "retry_us=0 result=ready"),
            (4, "14523", "1999"), (4, "14523 retry_us=0 retry_delta_us=0 result=late",
                                    "1999 retry_us=0 retry_delta_us=0 result=ready"),
            (5, "3156", "0"), (5, "3156", "4097"), (5, "3156", "3156 extra"),
        ):
            with self.subTest(step=i, new=new):
                rows = capture()
                self.assertIn(old, rows[i])
                rows[i] = rows[i].replace(old, new)
                with self.assertRaises(ValueError):
                    verify(rows, ELF)


if __name__ == "__main__":
    unittest.main()
