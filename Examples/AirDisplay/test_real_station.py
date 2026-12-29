"""Offline checks for a real_station.py display and receiver pairing."""
import json
import unittest

from real_station import validate


BOOT = "f123456789abcdef"


def history(**changes):
    data = dict(boot=BOOT, first=7, recovery=10, rows=[
        [701, 21300, 47000, 30000], None, None, [701, 21300, 47000, 55000]])
    return json.dumps({**data, **changes})


def recording():
    lines = ["# Round panel", "# source_boot=" + BOOT, "FLASH verified elf=" + "f" * 64,
             "DISPLAY ready mode=spi port=80 strip=4800",
             "DISPLAY startup touch=ESP_ERR_NOT_FOUND rtc=ESP_OK draw_us=53427"]

    def draw(poll, state, seq, age, page):
        lines.append(f"DISPLAY state={state} seq={seq} age_s={age} page={page} draw_us=56430 "
                     f"hash=00000000 stack=4648 worker=4628 heap=293784 dma=278528 poll={poll}")

    draw(0, "WAITING", 0, 0, 0)
    draw(1, "WAITING", 0, 0, 0)
    draw(2, "LIVE", 7, 0, 0)
    draw(2, "LIVE", 7, 0, 1)
    draw(3, "LIVE", 7, 11, 1)
    draw(3, "STALE", 7, 12, 1)  # threshold crossed before the next reply
    draw(4, "STALE", 7, 13, 2)
    draw(5, "OFFLINE", 7, 14, 2)
    draw(6, "LIVE", 8, 1, 2)  # missing in receiver history
    draw(7, "LIVE", 10, 0, 0)
    draw(8, "STALE", 10, 12, 0)
    draw(9, "STALE", 10, 13, 0)
    return "\n".join(lines)


class TestRealStation(unittest.TestCase):
    def test_gaps_taps_and_redraws(self):
        text = recording()
        result = validate(text, history())
        self.assertEqual(result, dict(boot=BOOT, polls=9, page_changes=3, recovered=8,
                                      newest=10, age_s=13, history_missing=[8, 9],
                                      display_missing=[9], gaps_seen=[8],
                                      states=dict(LIVE=4, WAITING=1, STALE=3, OFFLINE=1)))
        html = '<script type="application/json" id="history">' + history(source="scd4x") + '</script>'
        self.assertEqual(validate(text, html), result)
        self.assertEqual(validate(text + "\n" + text.splitlines()[-1], history()), result)
        with self.assertRaises(ValueError):
            validate(text, html + html)

    def test_history(self):
        for change in [dict(boot="0" * 16), dict(first=0), dict(first=8), dict(first=True),
                       dict(recovery=11), dict(recovery=7), dict(source="generated"),
                       dict(rows=[]), dict(rows=[None] * 4)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(recording(), history(**change))
        for bad in [[702], [700, 21000, 48000, 30000], [700, 21000, 48000, 29999],
                    [None, 21300, 47000, 55000], [700, 21300, 100001, 55000],
                    [False, 21300, 47000, 55000]]:
            data = json.loads(history())
            data["rows"][-1] = bad
            with self.subTest(row=bad), self.assertRaises(ValueError):
                validate(recording(), json.dumps(data))

    def test_display(self):
        text = recording()
        for original, replacement in [
            ("# source_boot=", "# missing="),
            ("FLASH verified", "FLASH unverified"),
            ("mode=spi", "mode=headless"),
            ("port=80", "port=8110"),
            ("startup", "halted"),
            ("poll=3", "poll=3\nRebooting..."),
            ("hash=00000000", "hash=aaaaaaaa"),
            ("stack=4648", "stack=4000"),
            ("poll=4", "poll=5"),
            ("page=1", "page=2"),
            ("age_s=0 page=1", "age_s=0 page=3"),
            ("seq=7 age_s=0 page=1", "seq=8 age_s=0 page=1"),
            ("LIVE seq=7 age_s=0 page=1", "OFFLINE seq=7 age_s=0 page=1"),
            ("STALE seq=7 age_s=12", "LIVE seq=7 age_s=12"),
            ("STALE seq=7 age_s=13", "STALE seq=7 age_s=11"),
            ("OFFLINE seq=7 age_s=14", "OFFLINE seq=7 age_s=12"),
            ("OFFLINE seq=7", "OFFLINE seq=8"),
            ("OFFLINE seq=7 age_s=14", "WAITING seq=0 age_s=0"),
            ("LIVE seq=8", "LIVE seq=7"),
            ("LIVE seq=10", "LIVE seq=11"),
            ("STALE seq=10 age_s=13", "STALE seq=8 age_s=14"),
        ]:
            with self.subTest(original=original):
                self.assertIn(original, text)
                with self.assertRaises(ValueError):
                    validate(text.replace(original, replacement, 1), history())

    def test_missing_recovery_or_final_stale(self):
        rows = recording().splitlines()
        with self.assertRaisesRegex(ValueError, "newest"):
            validate("\n".join(rows[:-2]), history())
        early = "\n".join(rows[:-4]).replace("OFFLINE seq=7", "STALE seq=7")
        with self.assertRaisesRegex(ValueError, "recovery"):
            validate(early, history(rows=[[640, 20900, 51000, 25400]], recovery=None))


if __name__ == "__main__":
    unittest.main()
