"""Offline checks for the HTTP / panel / WebSocket observation interval."""
import unittest

from observe import check


def sample(age, **changes):
    return dict(boot="feed000000000001", sequence=7, ppm=838, temp_mc=-1200, rh_milli=52000,
                age_ms=age, uptime_ms=15000+age, result="none", sensor_error=0,
                revision=3, limit=1000, warning="normal") | changes


def panel(state, age):
    return (f"SAMPLE boot={state['boot']} seq={state['sequence']} ppm={state['ppm']} "
            f"temp_mc={state['temp_mc']} rh_milli={state['rh_milli']} age_ms={age} error=0")


class Observation(unittest.TestCase):
    def test_setting_changes_do_not_change_a_conversion(self):
        previous = sample(50)
        before = sample(1050, revision=4, limit=810, warning="awaiting")
        after = sample(1060, revision=5, limit=0, warning="disabled")
        self.assertEqual(check(before, panel(before, 1055), after, previous), 7)
        self.assertEqual(check(after, panel(after, 1060), after, after), 7)

    def test_new_conversion_on_either_side_of_the_panel_or_between_polls(self):
        old = sample(4996)
        new = sample(4, sequence=8, uptime_ms=20004, ppm=942)
        self.assertEqual(check(old, panel(old, 4998), new), 7)
        self.assertEqual(check(old, panel(new, 2), new), 8)
        self.assertEqual(check(new, panel(new, 4), new, old), 8)

    def test_a_locally_consistent_poll_cannot_rewrite_the_previous_sample(self):
        before, after = sample(1050), sample(1060)
        for field in ("ppm", "temp_mc", "rh_milli", "uptime_ms"):
            previous = sample(50)
            previous[field] += 1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "one identity"):
                check(before, panel(before, 1055), after, previous)

    def test_monotonic_age_alone_does_not_prove_a_fixed_acquisition_time(self):
        before = sample(100)
        with self.assertRaisesRegex(ValueError, "acquisition times"):
            check(before, panel(before, 105), sample(110, uptime_ms=15111))

    def test_regressions_between_polls(self):
        before = sample(1050)
        for change in ({"boot":"feed000000000002"}, {"sequence":8},
                       {"age_ms":1051, "uptime_ms":16051}, {"sequence":6, "revision":4}):
            previous = sample(50) | change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "regressed"):
                check(before, panel(before, 1055), sample(1060), previous)

    def test_panel_must_match_the_bracketing_samples(self):
        before, after = sample(100), sample(110)
        for row in (panel(before, 99), panel(before, 111), panel(sample(105, ppm=839), 105)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                check(before, row, after)


if __name__ == "__main__":
    unittest.main()
