"""Check matched client windows, including an independent pass over the raw SET requests."""
import re
from statistics import median
import unittest
from zipfile import ZipFile

import paired
import study


def window(seq, *values):
    return study.Window(seq, 1, [(study.Call("SET", i, i + rtt, rtt, seq), "outside")
                                 for i, rtt in enumerate(values)])


class Matched(unittest.TestCase):
    def test_weight_and_ties(self):
        # Seven calls in one window move the pooled median without adding pairs.
        pairs = [(window(1, *([40] * 7)), window(4, 30)),
                 (window(64, 1), window(67, 2, 2)),
                 (window(127, 6, 7), window(130, 5, 8)),
                 (window(190, 9, 9), window(193, 9))]
        first = pairs[-1][0].calls
        first[0] = first[0][0], "overlap"
        rows = paired.contrast(pairs)
        self.assertIn("difference=+33.5", rows[0])
        self.assertIn("higher/equal/lower=1/2/1 median=+0.00", rows[1])
        self.assertIn("higher/equal/lower=1/1/2 median=-0.50", rows[2])
        self.assertTrue(rows[-1].endswith("outside,overlap"))

    def test_missing_partner_cannot_shift_later_pairs(self):
        pairs = [(window(1, 9), window(4)), (window(64), window(67, 4))]
        with self.assertRaisesRegex(ValueError, "append 4"):
            paired.contrast(pairs)

    def test_rate_changes_membership_and_label(self):
        intervals = {64: (1_000_000, 1_020_000), 67: (4_000_000, 4_020_000)}
        stamps = [(0, 0, 0, 1), (3_000_000, 3_000_000, 3_000_000, 1)]
        calls = [study.Call("GET", t, t + 10_000, 10_000)
                 for t in (995_000, 1_502_000, 3_700_000)]
        usual, wide = [study.windows(intervals, [1, 64], calls, stamps, ppm) for ppm in (1000, 10_000)]
        self.assertEqual(usual[0][0].calls, [(calls[0], "overlap")])
        result = paired.sensitivity(10_000, wide, paired.classifications(usual))
        self.assertIn("0/1/1", result)
        self.assertIn("added=1 removed=0 relabeled=1", result)
        result = paired.sensitivity(1000, usual, paired.classifications(wide))
        self.assertIn("added=0 removed=1 relabeled=1", result)

    def test_raw_set_windows(self):
        # One USB observation near each append suffices to decide membership
        # in this trace. Check both extremes without using the alignment code.
        with ZipFile(paired.HERE / "results/clients.zip") as source:
            writes = source.read("writes").decode("ascii")
            stamps = [tuple(map(int, row.split(b","))) for row in source.read("stamps").splitlines()]
            console = source.read("console").decode("ascii")
        with ZipFile(paired.HERE.parent / "Backlog/results/trial.zip") as source:
            monitor = source.read("01.txt")
        run = paired.packet.replay(paired.HERE / "results/clients.zip", study.FILES,
                                   lambda folder: study.observe(folder, monitor))
        pairs = study.windows(run.intervals, run.rotations, *run.clients["SET"], paired.PPM)
        self.assertEqual([(a.sequence, b.sequence) for a, b in pairs],
                         [(i, i + 3) for i in range(109, 677, 63)])
        groups = [[], []]
        differences = []
        for pair in pairs:
            values = []
            for side, selected in enumerate(pair):
                seq = selected.sequence
                start = int(re.search(rf"APPEND seq={seq} begin_us=(\d+)", writes)[1])
                a, b, tick = min(stamps, key=lambda stamp: abs(stamp[2] - start))
                distance = start - tick
                self.assertLessEqual(abs(distance), 2_000_000)
                slack = (abs(distance) + 999) // 1000  # 1000 ppm, rounded out
                limits = a + distance - slack, b + distance + slack
                self.assertLess(limits[1] - limits[0], 1_000_000)
                rows = re.findall(rf"BEGIN target={seq} command=SET ppm=1000 start_us=(\d+)\n"
                                  r"SET ppm=1000 att=0 roundtrip_us=(\d+)\nEND PASS", console)
                for edge in limits:
                    raw = [(int(t), int(r)) for t, r in rows if abs(int(t) - edge) <= 500_000]
                    self.assertEqual(raw, [(c.begin, c.rtt) for c, _ in selected.calls])
                values.append([r for _, r in raw])
                groups[side].extend(values[-1])
            differences.append(median(values[0]) - median(values[1]))
        self.assertEqual([median(group) for group in groups], [56066, 41124])
        self.assertEqual(median(differences), 7481.25)
        self.assertEqual(sum(d > 0 for d in differences), 6)


if __name__ == "__main__":
    unittest.main()
