"""Replay the panel independently of the balanced timing cutoff."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from panel_history import history, replay
from test_trial import fixture, IMAGES, LIVE


def view(n, state, seq, age):
    return (f"DISPLAY state={state} seq={seq} age_s={age} page=0 draw_us=50 hash=00000000 "
            f"stack=4000 worker=5000 heap=100000 dma=81920 poll={n} boot={LIVE} "
            "ppm=500 temp_mc=-125 rh_milli=17000")


def attempt(n, state, seq, age):
    timeout = (1200, 2000, 2000, 1200)[(n-1) % 4]
    result = "ok" if state in ("LIVE", "STALE") else state
    return [f"POLL n={n} timeout_ms={timeout} elapsed_ms=100 result={result}", view(n, state, seq, age)]


class History(unittest.TestCase):
    def test_recorded_boot(self):
        result = Path(__file__).parent / "results"
        history = replay(result / "trial.zip", (result / "images.txt").read_text())
        self.assertEqual(history["boot"], "e0151e8673b10e24")
        self.assertEqual((history["polls"], history["redraws"]), (2771, 33))
        self.assertEqual(history["partial_block"], [2769, 2770, 2771])
        self.assertEqual((history["balanced_polls"], history["after_last_live"]), (2768, 5))
        window = history["live_window"]
        self.assertEqual((window["first"], window["last"], window["live_polls"]), (1, 2766, 2763))
        short, long = (window["by_timeout"][ms] for ms in ("1200", "2000"))
        self.assertEqual((short["polls"], long["polls"], short["failures"], long["failures"]),
                         (1383, 1383, 3, 0))
        self.assertEqual(long["live_over_1200_ms"], [dict(poll=1330, elapsed_ms=1999),
                                                    dict(poll=2562, elapsed_ms=1764)])
        for policy, count, hits in (("rejected", 12, 43), ("saved", 722, 2720)):
            coverage = history[policy]
            self.assertEqual((coverage["readings"], coverage["live_readings"], coverage["live_polls"]),
                             (count, count, hits))
        runs = history["failures"]
        self.assertEqual([(r["first"], r["last"], r["retained_seq"], r["next_live"], r["next_seq"])
                          for r in runs], [(20, 20, 6, 21, 6), (2144, 2144, 568, 2145, 569),
                                           (2352, 2352, 623, 2353, 624), (2767, 2771, 734, None, None)])
        self.assertEqual(runs[-1]["timeout_ms"], {"1200":2, "2000":3})
        self.assertEqual(runs[-1]["retained_values"], dict(ppm=423, temp_mc=21740, rh_milli=27617))
        self.assertEqual((runs[-1]["request_ms"], runs[-1]["last_age_s"]), (8465, 15))

    def make_trial(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        fixture(self.folder)
        self.log = self.folder / "panel.txt"
        self.start = self.log.read_text()

    def check_extra(self, extra):
        self.log.write_text(self.start + "\n".join(extra) + "\n")
        return history(self.folder, IMAGES)

    def test_synthetic_comparison_and_partial_recovery(self):
        self.make_trial()
        base = history(self.folder, IMAGES)
        self.assertEqual((base["failures"], base["partial_block"]), ([], []))
        self.assertEqual(base["rejected"]["unseen"], list(range(1, 11)))
        rows = attempt(5, "OFFLINE", 14, 3)
        rows.insert(1, view(4, "LIVE", 14, 2))  # Timer redraw after the new poll returned.
        rows.extend(attempt(6, "OFFLINE", 14, 5))
        rows.extend(attempt(7, "LIVE", 15, 1))
        result = self.check_extra(rows)
        self.assertEqual(result["redraws"], 1)
        self.assertEqual(result["partial_block"], [5, 6, 7])
        self.assertEqual(result["after_last_live"], 0)
        run, = result["failures"]
        self.assertEqual((run["prior_live"], run["polls"], run["next_live"]), (4, 2, 7))

    def test_successful_fetch_can_still_be_stale(self):
        self.make_trial()
        rows = attempt(5, "OFFLINE", 14, 8) + attempt(6, "STALE", 14, 12) + attempt(7, "LIVE", 15, 0)
        run, = self.check_extra(rows)["failures"]
        self.assertEqual((run["polls"], run["next_live"]), (1, 7))

    def test_reject_contradictions_outside_the_balanced_comparison(self):
        self.make_trial()
        poll, offline = attempt(5, "OFFLINE", 14, 3)
        for invalid in ([poll], [poll, view(5, "LIVE", 14, 3)],
                        [poll, view(5, "OFFLINE", 15, 3)], [poll, offline.replace("ppm=500", "ppm=501")],
                        [poll, offline, view(5, "OFFLINE", 14, 2)], [poll] + attempt(6, "LIVE", 15, 2)):
            with self.subTest(rows=invalid), self.assertRaises(ValueError):
                self.check_extra(invalid)
        self.start = self.start.replace("ppm=500", "ppm=501", 1)
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.check_extra([poll, offline])


if __name__ == "__main__":
    unittest.main()
