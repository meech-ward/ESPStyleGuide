"""Exercise panel retention with a measured interruption and two synthetic holds."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from panel import check, extract, missed_ranges, steady_polls
from test_report import LONG, synthetic


def scheduled_views():
    # Deliberately start late and stop early. Not every conversion needs a poll.
    poll = 3
    for seq in range(4, 8639):
        hour, second = divmod((seq - 1) * 5, 3600)
        state, shown, age = "LIVE", seq, 0
        if hour in (0, 6) and 60 < second < 660:
            age = second - 60
            state, shown = "OFFLINE", seq - age // 5
        if hour == 6 and 60 < second <= 70:
            # A pending GET may age the live sample into STALE before OFFLINE.
            if second == 65:
                continue
            state, age = "STALE", 12
        else:
            poll += 1
        yield (f"DISPLAY state={state} seq={shown} age_s={age} page=0 draw_us=20000 hash=00000000 "
               f"stack=4920 worker=4900 heap=290000 dma=270336 poll={poll} "
               "boot=000000000000000a ppm=500 temp_mc=20200 rh_milli=35000")


class Panel(unittest.TestCase):
    def test_missed_first_middle_and_last_samples(self):
        self.assertEqual(missed_ranges({3, 4, 6}, 8), [[1, 2], [5, 5], [7, 8]])
        self.assertEqual(missed_ranges(set(), 2), [[1, 2]])
        self.assertEqual(missed_ranges({1, 2}, 2), [])

    def test_measured(self):
        result = check(LONG)
        hold, = result["holds"]
        self.assertEqual((hold["retained_seq"], hold["resumed_seq"]), (4, 132))
        self.assertEqual((hold["oldest_retained_s"], hold["rows_by_state"]), (607, {"OFFLINE": 544}))
        self.assertEqual(result["distinct_live"], 38)
        self.assertEqual(result["missing_live_ranges"], [[5, 131]])
        self.assertEqual(result["skipped_poll_numbers"], 0)

    def test_independent_polls_between_outages(self):
        def line(n, seq, state):
            return (f"DISPLAY state={state} seq={seq} age_s=2 page=0 draw_us=20000 hash=00000000 "
                    f"stack=4920 worker=4900 heap=290000 dma=270336 poll={n} "
                    "boot=000000000000000a ppm=500 temp_mc=20200 rh_milli=35000")

        rows = [line(1, 1, "LIVE"), line(2, 1, "OFFLINE"), line(2, 1, "OFFLINE"),
                line(3, 1, "OFFLINE"), line(4, 2, "LIVE"), line(5, 2, "OFFLINE"),
                line(6, 5, "LIVE"), line(7, 5, "OFFLINE"), line(8, 8, "LIVE"),
                line(9, 8, "OFFLINE"), line(11, 9, "LIVE")]
        result = steady_polls(rows, [dict(after_seq=3, first_empty_release=7)])
        self.assertEqual(result, dict(windows=2, first_view_by_state={"LIVE": 4, "OFFLINE": 3},
                                      numbering_breaks=1, longest_consecutive_offline_polls=2,
                                      offline_followed_by_live=1))

    def test_private_capture(self):
        rows = (LONG / "panel.txt").read_text().splitlines()
        boot = (LONG / "01.txt").read_text().split()[1][5:]
        other = rows[0].replace(boot, "fedcba9876543210")
        prefix = [other, "WIFI source=ok", "irrelevant"]
        suffix = [rows[-1].replace("seq=165", "seq=166"), other]
        self.assertEqual(extract(prefix + rows + suffix, boot, 165), rows)
        for line in [other, rows[0][:-18], "DISPLAY halted error=ESP_FAIL"]:
            with self.subTest(line=line), self.assertRaises(ValueError):
                extract(rows[:10] + [line] + rows[10:], boot, 165)

    def test_bad_observation(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ["01.txt", "server.txt", "readings.csv"]:
                (folder / name).write_bytes((LONG / name).read_bytes())
            path = folder / "panel.txt"
            good = (LONG / "panel.txt").read_text()
            for old, new in [("ppm=540", "ppm=541"), ("temp_mc=26709", "temp_mc=26700"),
                             ("rh_milli=26337", "rh_milli=26000"), ("OFFLINE seq=4", "OFFLINE seq=5"),
                             ("age_s=13 ", "age_s=0 "), ("OFFLINE seq=4 age_s=13", "LIVE seq=4 age_s=13")]:
                with self.subTest(old=old), self.assertRaises(ValueError):
                    self.assertIn(old, good)
                    path.write_text(good.replace(old, new, 1))
                    check(folder)
            path.write_text("".join(line for line in good.splitlines(True)
                                    if "OFFLINE seq=4 age_s=2" not in line))
            with self.assertRaisesRegex(ValueError, "age trace"):
                check(folder)
            path.write_text(good[:good.index("DISPLAY state=LIVE seq=132")])
            with self.assertRaisesRegex(ValueError, "missing live"):
                check(folder)

    def test_overnight(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            synthetic(folder)
            source = folder / "private.log"
            views = list(scheduled_views())
            source.write_text("unrelated\n" + "\n".join(views) + "\n")
            summary = check(folder, 12, source)
            self.assertEqual((summary["first_matched"], summary["last_matched"]), (4, 8638))
            self.assertEqual([hold["resumed_seq"] for hold in summary["holds"]], [133, 4453])
            self.assertEqual(summary["holds"][1]["rows_by_state"]["STALE"], 1)
            self.assertEqual(check(folder, 12), summary)
            with self.assertRaises(FileExistsError):
                check(folder, 12, source)
            (folder / "panel.txt").unlink()
            source.write_text("\n".join(line for line in views if "OFFLINE seq=4333 " not in line))
            with self.assertRaisesRegex(ValueError, "aged offline"):
                check(folder, 12, source)
            self.assertFalse((folder / "panel.txt").exists())


if __name__ == "__main__":
    unittest.main()
