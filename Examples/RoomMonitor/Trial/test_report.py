"""Regression checks using the simulated application trace and synthetic readers."""
from pathlib import Path
import unittest

from report import report, stats

APP = Path(__file__).resolve().parents[1] / "results/app.txt"
MONITOR = ("ROOM boot=" + APP.read_text().rsplit("ROOM boot=", 1)[1]).splitlines()
BOOT = "0fedcba123456789"
OTHER = "feedfacecafebeef"


def view(poll, seq, state="LIVE", age=0, boot=BOOT):
    payload = (f"boot={boot} ppm=500 temp_mc=25003 rh_milli=37002" if seq else
               "boot=0000000000000000 ppm=0 temp_mc=0 rh_milli=0")
    return (f"DISPLAY state={state} seq={seq} age_s={age} page=0 draw_us=12345 hash=00000000 "
            f"stack=2000 worker=3000 heap=45000 dma=24000 poll={poll} {payload}")


class Compare(unittest.TestCase):
    def test_partial_capture_does_not_call_uncaptured_ends_losses(self):
        rows = [view(20, 2), view(21, 2, age=1), view(22, 4, "SENSOR")]
        data = report(MONITOR, rows)["panel"]
        self.assertEqual((data["first_matched"], data["last_matched"]), (2, 4))
        self.assertEqual((data["monitor_count_before"], data["monitor_count_after"]), (1, 1))
        self.assertEqual(data["unseen_inside"], [3])
        self.assertEqual(data["matched_never_live"], [4])
        self.assertEqual(data["distinct_live"], 1)
        self.assertEqual(data["matched_rows_by_state"], {"LIVE": 2, "SENSOR": 1})

    def test_panel_can_extend_past_either_end(self):
        fragment = [row for row in MONITOR if not row.startswith(("ROOM seq=1 ", "ROOM seq=5 "))]
        data = report(fragment, [view(k, k) for k in range(1, 7)])["panel"]
        self.assertEqual(data["distinct_matched"], 3)
        self.assertEqual(data["panel_ids_before"], [1])
        self.assertEqual(data["panel_ids_after"], [5, 6])

    def test_outage_redraw_and_reconnect(self):
        rows = [view(0, 0, "SET SOURCE"), view(1, 0, "WAITING"), view(2, 1, age=11),
                view(2, 1, "STALE", age=12), view(3, 1, "OFFLINE", age=14),
                view(3, 1, "OFFLINE", age=15), view(5, 2), view(1, 3)]
        data = report(MONITOR, rows)["panel"]
        self.assertEqual(data["same_poll_redraws"], 2)
        self.assertEqual(data["poll_counter_restarts"], 1)
        self.assertEqual(data["skipped_poll_numbers"], 1)
        self.assertEqual(data["distinct_live"], 3)
        self.assertEqual(data["matched_rows_by_state"], {"LIVE": 3, "STALE": 1, "OFFLINE": 2})

    def test_client_replaced_after_the_first_poll(self):
        rows = [view(1, 0, "OFFLINE"), view(1, 2), view(1, 2, age=1)]
        data = report(MONITOR, rows)["panel"]
        self.assertEqual(data["poll_counter_restarts"], 1)
        self.assertEqual(data["same_poll_redraws"], 1)

    def test_payload_and_identity(self):
        for before, after in [("ppm=500", "ppm=501"), ("temp_mc=25003", "temp_mc=25004"),
                              ("rh_milli=37002", "rh_milli=37003"), (BOOT, OTHER)]:
            with self.subTest(field=before), self.assertRaises(ValueError):
                report(MONITOR, [view(2, 2), view(3, 2, age=1).replace(before, after)])
        rows = [view(1, 5, boot=OTHER), view(2, 1)]
        self.assertEqual(report(MONITOR, rows, allow_other_boots=True)["panel"]["other_boot_rows"], 1)
        with self.assertRaises(ValueError):
            report(MONITOR, rows[:1], allow_other_boots=True)
        with self.assertRaises(ValueError):
            report(MONITOR, [view(1, 6)])

    def test_contradictory_evidence(self):
        for row in [view(12, 1, age=12), view(12, 1, "STALE", age=11), view(12, 0),
                    view(11, 2), view(12, 2, "OFFLINE"), view(12, 1, age=1),
                    view(10, 2), view(12, 1).split(" boot=")[0]]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                report(MONITOR, [view(11, 1, age=2), row])
        for lines in [MONITOR * 2, MONITOR[1:], [s for s in MONITOR if not s.startswith("ROOM seq=3 ")]]:
            with self.assertRaises(ValueError):
                report(lines, [view(12, 1)])

    def test_timings_stay_with_their_observer_and_outcome(self):
        edits = ["BLE edit att=129 service_us=3", "BLE edit att=0 service_us=120",
                 "BLE edit att=0 service_us=190", "WEB edit result=saved service_us=255"]
        read = (f"READ boot={BOOT} revision=1 limit=400 default=0 ppm=500 fault=0 "
                "warning=pending latest=none storage_fault=0 uncertain=0 armed=1 roundtrip_us=18000")
        console = [read, "SET ppm=456 att=129 roundtrip_us=88000", "SET needs=READ",
                   "FAIL stage=write_unconfirmed status=3"]
        data = report(MONITOR + edits, [view(1, 1)], console)
        self.assertEqual(data["ble_service_us_by_att"]["0"]["median"], 155)
        self.assertEqual(data["ble_service_us_by_att"]["129"]["n"], 1)
        self.assertEqual(data["web_service_us_by_result"]["saved"]["max"], 255)
        self.assertEqual(data["s3"]["set_roundtrip_us_by_att"]["129"]["max"], 88000)
        self.assertEqual(data["s3"]["read_roundtrip_us"]["min"], 18000)
        self.assertEqual(data["s3"]["failed_stages"], {"write_unconfirmed": 1})
        self.assertNotIn("panel", report(MONITOR, None, console))
        self.assertEqual(stats(range(1, 21))["p95"], 19)
        for row in [read.replace(BOOT, OTHER), "FAIL stage=write", "SET ppm=456 att=129"]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                report(MONITOR, [view(1, 1)], [read, row])


if __name__ == "__main__":
    unittest.main()
