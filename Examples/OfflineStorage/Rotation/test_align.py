"""Test interval evidence with synthetic clocks only."""
from itertools import permutations
import unittest

from align import correlate, overlap


class Correlation(unittest.TestCase):
    def test_overlap_and_delayed_reply(self):
        # Requests can overlap and finish out of order. The slow reply
        # still limits one end without shifting everything to its midpoint.
        rows = [(3000, 5000, 1000, 1), (4200, 4210, 2000, 1), (3302, 7100, 1100, 1)]
        for order in permutations(rows):
            self.assertEqual(correlate(1300, 1600, order, slack_ppm=0), (3502, 3510, 3802, 3810))

    def test_millisecond_floor(self):
        # A stamp of 1 ms could have been recorded at tick 1000 or 1999.
        rows = [(10000, 10002, 1000, 1000)]
        self.assertEqual(correlate(1200, 1500, rows, slack_ppm=0), (9201, 10202, 9501, 10502))
        rows.append((10500, 10500, 2000, 1))
        self.assertEqual(correlate(1200, 1500, rows, slack_ppm=0), (9700, 9700, 10000, 10000))
        rows.append((9999, 9999, 2000, 1000))
        with self.assertRaises(ValueError):
            correlate(1200, 1500, rows)

    def test_drift_and_outward_rounding_in_both_directions(self):
        base = 10**17 + 17  # These microseconds no longer fit exactly in a double.
        rows = [(base, base, 3000, 1)]
        self.assertEqual(correlate(1500, 4001, rows), (base-1502, base-1498, base+999, base+1003))
        self.assertEqual(correlate(1500, 4001, rows, slack_ppm=0),
                         (base-1500, base-1500, base+1001, base+1001))

    def test_rate_can_change(self):
        # Offset agrees at both observations. A clock can still gain or
        # lose one microsecond between them and return to the same offset.
        rows = [(0, 0, 0, 1), (2000, 2000, 2000, 1)]
        self.assertEqual(correlate(1000, 2000, rows), (999, 1001, 2000, 2000))

    def test_conflict_even_when_extrapolations_rejoin(self):
        # At the append, projections from the two stamps overlap, but the
        # clock could not have advanced 900 us in the first 20 device us.
        rows = [(7_000_000, 7_000_000, 1_000_000, 1), (7_000_900, 7_000_900, 1_000_020, 1)]
        with self.assertRaises(ValueError):
            correlate(2_000_000, 2_100_000, rows)

    def test_neighborhood(self):
        first, last = 2_000_001, 2_000_006
        anchors = [(1, 1, 1, 1), (4_000_006, 4_000_006, 4_000_006, 1)]
        remote = [(2000, 2000, 0, 1), (9_000_000, 9_000_000, 4_000_007, 1)]
        self.assertEqual(correlate(first, last, anchors + remote, slack_ppm=0), (first, first, last, last))
        for rows in [[], remote, anchors[:1], anchors[1:]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                correlate(first, last, rows)

    def test_bad_inputs(self):
        for row in [(1, 0, 2, 1), (1, 1, 1, 0), (1, 2, 1), (1, 2, True, 1), (1, 2.0, 1, 1)]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                correlate(1, 2, [row])
        for first, last, tolerance in [(1, 1, 0), (2, 1, 0), (1, 2, -1), (1, 2, 1_000_000)]:
            with self.assertRaises(ValueError):
                correlate(first, last, [(1, 2, 1, 1)], slack_ppm=tolerance)


class Overlap(unittest.TestCase):
    def test_boundaries(self):
        limits = (10, 13, 20, 26)
        for client in [(0, 10), (26, 30)]:
            self.assertEqual(overlap(*client, limits), "outside")
        for client in [(8, 13), (20, 30), (10, 11), (24, 25)]:
            self.assertEqual(overlap(*client, limits), "uncertain")
        for client in [(9, 27), (12, 14), (19, 22), (13, 20)]:
            self.assertEqual(overlap(*client, limits), "overlap")

    def test_short_operation_with_uncertain_position(self):
        limits = (10, 30, 12, 32)
        self.assertEqual(overlap(13, 16, limits), "uncertain")
        self.assertEqual(overlap(11, 31, limits), "overlap")
        for first, last, bounds in [(1, 1, limits), (3, 1, limits), (1, 2, (10, 9, 20, 21))]:
            with self.assertRaises(ValueError):
                overlap(first, last, bounds)


if __name__ == "__main__":
    unittest.main()
