"""Check the rendered text independently from the device's integer units."""
import json
import unittest

from views import compare_views, tenths


BOOT = "1234567890abcdef"
MONITOR = [
    f"ROOM seq={n} ms={5000*n} ppm=598 temp_mc=23750 rh_milli=37155 "
    "rev=1 limit=1000 streak=0 archive=queued stack=4076 minimum=199999" for n in range(1, 4)
]


def row(width, n, **changes):
    data = dict(width=width, boot=BOOT, revision="1", status="Connected",
                reading=f"Sample #{n}", ppm="598", temperature="23.8", humidity="37.2")
    return json.dumps(data | changes)


class Views(unittest.TestCase):
    def test_historical_and_skipped(self):
        lines = [row(390, 1), row(1250, 1), row(390, 1, status="Refreshing", reading="Last reading #1"),
                 row(1250, 2), row(390, 3), row(1250, 3)]
        observed = compare_views(MONITOR, BOOT, lines)
        self.assertEqual(observed["390"], dict(first=1, last=3, distinct=2, missed=[2], disconnected_rows=1))
        self.assertEqual(observed["1250"]["distinct"], 3)
        self.assertEqual(observed["both"], 2)

    def test_rounded_labels(self):
        self.assertEqual([tenths(v) for v in (23750, -23750, 23550, 23450)], ["23.8", "-23.8", "23.6", "23.4"])

    def test_wrong_view(self):
        for change in (dict(boot="old"), dict(revision="2"), dict(ppm="599"), dict(temperature="23.7"),
                       dict(humidity="38"), dict(reading="Sample #4"), dict(status="Refreshing")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compare_views(MONITOR, BOOT, [row(390, 1), row(1250, 1), row(390, 2, **change), row(1250, 2)])


if __name__ == "__main__":
    unittest.main()
