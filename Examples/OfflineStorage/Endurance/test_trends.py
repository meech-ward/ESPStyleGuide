"""Measure matched post-recovery STATUS slots on a simulated trial."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from report import report
from test_report import synthetic
from test_trial import fixture
import trial
import trends


class Trends(unittest.TestCase):
    def test_archive(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            archive = folder / "trial.zip"
            trial.pack(folder, archive)
            result = trends.replay(archive)
            self.assertEqual(result["hours"][0], dict(
                hour=1, expected=50, missing=0, crossed=0, through_recovery=2,
                free_bytes=dict(n=48, min=240012, median=240035.5, p95=240057, max=240059),
                last_internal_minimum_bytes=219280))
            self.assertEqual(result["hours"][2]["missing"], 4)
            # Hour 3 lacks four early replies. Pairing by position would shift the rest.
            self.assertEqual(result["pairs"][2], dict(
                hours=[3, 9], earlier_only=0, later_only=4, lower=54,
                change_bytes=dict(n=54, min=-600, median=-600, p95=-600, max=-600)))
            self.assertNotIn("000000000000000a", json.dumps(result))

            # A plausible monitor log alone cannot stand in for the trial.
            with ZipFile(folder / "broken.zip", "w") as broken:
                for name in trial.FILES:
                    broken.writestr(name, b"" if name == "console.txt" else (folder / name).read_bytes())
            with self.assertRaisesRegex(ValueError, "final disconnect"):
                trends.replay(folder / "broken.zip")

    def test_late_reply_and_no_matches(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            synthetic(folder)
            path = folder / "01.txt"
            lines = path.read_text().splitlines()
            # Delay one STATUS print until after the next sampler row.
            index = next(i for i, row in enumerate(lines) if "heap=240012 " in row)
            lines[index], lines[index + 1] = lines[index + 1], lines[index]
            # Leave two valid replies before and at the hour 7 drain, none later.
            lines = [row for row in lines if not ("stack=3204" in row and
                     "heap=239400 " not in row and "heap=239411 " not in row)]
            path.write_text("\n".join(lines) + "\n")
            result = trends.summarize(lines, report(folder, 12))
            first, later = result["hours"][0], result["hours"][6]
            self.assertEqual((first["crossed"], first["missing"], first["free_bytes"]["min"]),
                             (1, 0, 240013))
            self.assertEqual((later["missing"], later["free_bytes"]), (48, None))
            self.assertEqual(result["pairs"][0], dict(hours=[1, 7], earlier_only=47, later_only=0,
                                                       lower=0, change_bytes=None))

    def test_isolated_low(self):
        change = trends.pair(2, {3: 7000, 4: 7000, 5: 7000}, {3: 3000, 4: 7000, 5: 7001})
        self.assertEqual(change["lower"], 1)
        self.assertEqual(change["change_bytes"], dict(n=3, min=-4000, median=0, p95=1, max=1))


if __name__ == "__main__":
    unittest.main()
