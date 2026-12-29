"""Synthetic checks for the offline AirDisplay comparison."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from .report import report
else:
    from report import report

BOOT = "0123456789abcdef"


def draw(poll, seq, state, age=0):
    sample = f"boot={BOOT} ppm=612 temp_mc=-1500 rh_milli=53000" if seq else (
        "boot=0000000000000000 ppm=0 temp_mc=0 rh_milli=0")
    return (f"DISPLAY state={state} seq={seq} age_s={age} page=0 draw_us=58313 hash=00000000 "
            f"stack=4968 worker=4688 heap=293660 dma=278528 poll={poll} {sample}")


def capture(cycles=1, faults=None, close=()):
    rows = []
    seq = kept = 0
    for n in range(1, 48 * cycles + 1):
        reuse = 13 <= (n - 1) % 48 + 1 <= 36
        mode = "reuse" if reuse else "fresh"
        carried = kept
        opened = 10 if carried else 100
        connected = 1 - carried
        fault = (faults or {}).get(n)
        headers, body, status = 20, 5, 200
        if fault in ("open", "headers", "http"):
            result, state, body = "offline", "OFFLINE", 0
            if fault == "open":
                connected = status = headers = 0
            elif fault == "headers":
                status, headers = 0, 1_250_000
            else:
                status = 503
        elif fault == "invalid":
            result, state = "invalid", "BAD DATA"
        else:
            seq, result, state = n, "ok", "LIVE"
        kept = int(reuse and n % 12 != 0 and result == "ok" and n not in close)
        rows.append(f"FETCH n={n} mode={mode} timeout_ms=1200 carried={carried} connects={connected} "
                    f"open_us={opened} headers_us={headers} body_us={body} total_us={opened+headers+body} "
                    f"status={status} result={result} kept={kept}")
        rows.append(draw(n, seq, state))
    return rows


class Trial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "capture.txt"

    def run_log(self, rows, cycles=1):
        self.log.write_text("\n".join(rows) + "\n")
        return report(self.log, cycles)

    def test_balanced_blocks_and_nonpersistent_success(self):
        summary = self.run_log(capture(2, close=(14,)), 2)
        a, b = summary["fresh"], summary["reuse"]
        self.assertEqual(summary["capture_sha256"], sha256(self.log.read_bytes()).hexdigest())
        self.assertEqual((summary["polls"], summary["boot"], summary["failed_runs"]), (96, BOOT, []))
        self.assertEqual((a["connects"], a["carried"], b["connects"], b["reuse_success"]), (48, 0, 5, 43))
        self.assertEqual(b["success_us"], dict(n=48, min=35, median=35, p95=125, max=125))
        self.assertEqual([b[key]["median"] for key in ("open_us", "headers_us", "body_us")], [10, 20, 5])
        pairs = summary["paired_reuse_minus_fresh"]
        self.assertEqual(pairs["median_success_us"]["median"], -90)
        self.assertEqual(pairs["p95_success_us"]["median"], 0)

    def test_failed_runs_and_phase_observations(self):
        rows = capture(faults={1: "open", 12: "headers", 13: "http", 15: "open", 17: "invalid",
                               19: "headers", 48: "open"})
        summary = self.run_log(rows)
        a, b = summary["fresh"], summary["reuse"]
        self.assertEqual(a["offline_stage"], dict(open=2, headers=1))
        self.assertEqual(b["offline_stage"], dict(http_status=1, open_or_headers=1, headers=1))
        self.assertEqual((b["success_us"]["n"], b["invalid"], b["failed_carried"]), (20, 1, 3))
        self.assertEqual(b["first_views"], {"LIVE": 20, "OFFLINE": 3, "BAD DATA": 1})
        self.assertEqual(summary["failed_runs"][1],
                         dict(first=12, last=13, polls=2, by_mode=dict(fresh=1, reuse=1), request_us=1250220))
        self.assertEqual(summary["failed_runs"][-1]["last"], 48)

    def test_pair_missing_success(self):
        summary = self.run_log(capture(2, {n: "open" for n in range(13, 37)}), 2)
        pairs = summary["paired_reuse_minus_fresh"]
        self.assertEqual(pairs["median_success_us"]["n"], 1)
        self.assertEqual(pairs["offline"]["median"], 12)

    def test_empty_and_sensor_are_successful_fetches(self):
        rows = capture()
        rows[1] = draw(1, 0, "WAITING")
        rows[3] = draw(2, 0, "SENSOR")
        rows[7] = draw(4, 3, "SENSOR", 12)
        rows[9] = draw(5, 3, "STALE", 13)
        fresh = self.run_log(rows)["fresh"]
        self.assertEqual(fresh["first_views"], {"WAITING": 1, "SENSOR": 2, "LIVE": 20, "STALE": 1})
        self.assertEqual(fresh["success_us"]["n"], 24)
        rows[11] = draw(6, 0, "WAITING")
        with self.assertRaises(ValueError):
            self.run_log(rows)
        with self.assertRaisesRegex(ValueError, "boot ID"):
            self.run_log(capture(faults=dict.fromkeys(range(1, 49), "open")))

    def test_old_redraw_after_fetch_and_first_view_only(self):
        rows = capture(faults={2: "headers"})
        rows[1] = draw(1, 1, "LIVE", 11)
        rows[3] = draw(2, 1, "OFFLINE", 13)
        rows.insert(3, draw(1, 1, "STALE", 12))
        rows.insert(1, draw(0, 0, "WAITING"))
        rows.insert(6, draw(2, 1, "OFFLINE", 14))
        result = self.run_log(rows)
        self.assertEqual(result["redraws"], 2)
        self.assertEqual(result["fresh"]["first_views"], {"LIVE": 23, "OFFLINE": 1})
        for i, row in [(4, draw(1, 1, "LIVE", 12)), (4, draw(1, 1, "LIVE", 9)),
                       (4, draw(1, 2, "LIVE", 0)), (5, draw(2, 1, "LIVE", 0)),
                       (6, draw(2, 1, "SENSOR", 15)), (6, draw(2, 1, "OFFLINE", 12))]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.run_log(rows[:i] + [row] + rows[i+1:])

    def test_reject_order_count_damage_or_restart(self):
        rows = capture()
        for bad in [[], rows[:-1], rows[:-2], rows * 2, rows[1:], rows[:4] + rows[2:],
                    rows[:3] + rows[4:], rows[:4] + rows[1:], ["rst:0x01"] + rows,
                    rows + ["DISPLAY ready mode=spi port=80 strip=4800"], rows + [""],
                    [rows[0] + "\v" + rows[1]] + rows[2:]]:
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                self.run_log(bad)
        for count in (0, 2, True):
            with self.assertRaises(ValueError):
                self.run_log(rows, count)

    def test_reject_contradictory_rows(self):
        rows = capture(faults={3: "headers", 8: "http", 15: "invalid"})
        for n, old, new in [
            (1, "n=1 ", "n=2 "), (1, "1200", "2000"), (1, "total_us=125", "total_us=124"),
            (1, "kept=0", "kept=1"), (1, "connects=1", "connects=0"), (1, "status=200", "status=404"),
            (3, "status=0", "status=200"), (3, "result=offline", "result=invalid"),
            (8, "body_us=0 total_us=120", "body_us=5 total_us=125"),
            (13, "mode=reuse", "mode=fresh"), (13, "carried=0", "carried=1"),
            (14, "connects=0", "connects=1"), (15, "kept=0", "kept=1"), (15, "invalid", "ok"),
            (24, "kept=0", "kept=1"), (25, "carried=0", "carried=1"), (37, "fresh", "reuse"),
            (2, BOOT, "abcd1234abcd1234"), (2, "LIVE", "OFFLINE"), (3, "OFFLINE", "LIVE"),
            (3, "seq=2", "seq=3"), (3, "ppm=612", "ppm=613"), (7, "seq=7", "seq=1"),
            (7, "rh_milli=53000", "rh_milli=100001"), (7, "poll=7", "poll=8"),
            (15, "BAD DATA", "OFFLINE"), (48, "hash=00000000", "hash=ffffffff")]:
            i = 2 * (n - 1)
            i += int(old not in rows[i])
            self.assertIn(old, rows[i])
            with self.subTest(n=n, old=old), self.assertRaises(ValueError):
                self.run_log(rows[:i] + [rows[i].replace(old, new, 1)] + rows[i+1:])

    def test_cli_detects_unreported_change(self):
        expected = self.log.with_suffix(".json")
        rows = capture()
        expected.write_text(json.dumps(self.run_log(rows)))
        command = [sys.executable, "-B", str(Path(__file__).with_name("report.py")), str(self.log),
                   "--cycles", "1", "--check", str(expected)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), json.loads(expected.read_text()))
        rows[1] = rows[1].replace("page=0", "page=1")
        self.run_log(rows)
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("digest", result.stderr)


if __name__ == "__main__":
    unittest.main()
