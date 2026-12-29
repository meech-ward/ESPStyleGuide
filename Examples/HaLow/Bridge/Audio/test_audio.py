"""Exercise sample integrity, the producer deadline and the offline playout model."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from replay import PERIOD, SAMPLES, check, distribution, playout, summarize
import run


def trial():
    shared = dict(ready=-500, run=12)
    tx = dict(shared, stop=980001, events=[[seq * PERIOD, 0] for seq in range(50)])
    rx = dict(shared, stop=2000000, pause=[], rejected=0,
              events=[[seq, seq * PERIOD + 1000] for seq in range(50)])
    trace = dict(format=1, path="tagged", count=50, pause_ms=0, run=12, tx=tx, rx=rx)
    trace["stats"] = summarize(trace)
    return trace


class Audio(unittest.TestCase):
    def test_pcm(self):
        data = run.packet(12, 0)
        self.assertEqual(len(data), 12 + 640)
        self.assertEqual(struct.unpack_from("!QI", data), (12, 0))
        self.assertEqual(struct.unpack("<320h", data[12:]), tuple(range(-32768, -32448)))
        self.assertEqual(run.valid_seq(data, 12, 50), 0)
        for wrong in (data[:-1], data + b"z", data[:-1] + b"z", run.packet(12, 50), run.packet(13, 0)):
            self.assertIsNone(run.valid_seq(wrong, 12, 50))

    def test_sender_stall_and_error(self):
        sock = Mock()
        sock.sendto.side_effect = [OSError(55, "full"), 652]
        with patch.object(run, "wait_until"), patch.object(run, "now", side_effect=[20000, 21000, 41000]):
            result = run.send(sock, ("127.0.0.1", 42420), 12, 0, 3)
        self.assertEqual(result["events"], [[20000, -1], [21000, 55], [41000, 0]])
        self.assertEqual(sock.sendto.call_count, 2)
        self.assertEqual(sock.sendto.call_args.args[0], run.packet(12, 2))

    def test_deadline(self):
        self.assertEqual(playout([19999, 40000, 60001, None], 20),
                         dict(played=1, late=2, gap_samples=960, longest_gap_ms=60))
        self.assertEqual(distribution(list(range(1, 21))), dict(median=10.5, p95=19, max=20))

    def test_receiver_stall(self):
        trace = trial()
        trace["pause_ms"] = 140
        trace["rx"]["pause"] = [320000, 460000]
        for seq in range(16, 23):
            trace["rx"]["events"][seq][1] = 460000
        stats = summarize(trace)
        self.assertEqual((stats["received"], stats["missing"]), (50, 0))
        self.assertEqual(stats["read_lag_us"]["max"], 140000)
        self.assertEqual(stats["spacing_error_us"]["max"], 139000)
        for delay, late in [(20, 7), (40, 6), (80, 4), (160, 0)]:
            self.assertEqual(stats["playout_ms"][str(delay)],
                             dict(played=50 - late, late=late, gap_samples=late * SAMPLES, longest_gap_ms=late * 20))

    def test_distinct_failures(self):
        trace = trial()
        trace["tx"]["events"][0] = [PERIOD, -1]
        trace["tx"]["events"][1][1] = 55
        trace["rx"]["events"] = [[3, 61000], [3, 61100], [2, 61200]] + trace["rx"]["events"][4:-1]
        trace["rx"]["rejected"] = 1
        stats = summarize(trace)
        for key in ("rejected", "send_errors", "skipped", "reordered", "duplicates", "missing"):
            self.assertEqual(stats[key], 1)
        self.assertEqual((stats["offered"], stats["sent"], stats["received"]), (50, 48, 47))
        self.assertEqual(stats["adjacent_pairs"], 46)
        self.assertEqual(stats["playout_ms"]["20"]["longest_gap_ms"], 60)
        self.assertEqual(stats["playout_ms"]["40"]["gap_samples"], 3 * SAMPLES)

    def test_silence(self):
        trace = trial()
        trace["rx"]["events"] = []
        stats = summarize(trace)
        self.assertIsNone(stats["spacing_error_us"])
        self.assertIsNone(stats["read_lag_us"])
        self.assertEqual(stats["missing"], 50)
        self.assertEqual(stats["playout_ms"]["160"]["gap_samples"], 16000)

    def test_inconsistent_trace(self):
        trace = trial()
        check(trace)
        for endpoint in ("rx", "tx"):
            for seq in range(50):
                for extra in (0, 2):
                    edited = deepcopy(trace)
                    events = edited[endpoint]["events"]
                    events[seq:seq+1] = [events[seq]] * extra
                    with self.assertRaises(ValueError):
                        check(edited)
        for endpoint, field, bad in [("rx", "run", 13), ("tx", "ready", 1),
                                     ("rx", "stop", 1999999), ("stats", "missing", 5),
                                     ("rx", "rejected", False), ("stats", "received", 50.0)]:
            edited = deepcopy(trace)
            edited[endpoint][field] = bad
            with self.assertRaises(ValueError):
                check(edited)
        trace["rx"]["events"][1][1] = 19999
        with self.assertRaises(ValueError):
            summarize(trace)

    def test_slot_bound(self):
        # Cross-check the deadline formula with an independent fixed ring.
        for path in (Path(__file__).parent / "results").glob("*.json"):
            trace = json.loads(path.read_bytes())
            for delay, row in check(trace)["playout_ms"].items():
                depth = int(delay) // 20
                ring = [None] * depth
                arrivals = iter(trace["rx"]["events"])
                seq, stamp = next(arrivals, (None, None))
                played = 0
                for due in range(trace["count"]):
                    while stamp is not None and stamp < (due + depth) * PERIOD:
                        if seq >= due:
                            self.assertLess(seq - due, depth)
                            self.assertIn(ring[seq % depth], (None, seq))
                            ring[seq % depth] = seq
                        seq, stamp = next(arrivals, (None, None))
                    slot = due % depth
                    if ring[slot] is not None:
                        self.assertEqual(ring[slot], due)
                        played += 1
                        ring[slot] = None
                self.assertEqual(played, row["played"])

    def test_archive(self):
        folder = Path(__file__).parent / "results"
        runs = set()
        for name, pause, lag95, worst, spacing95, late in (
                ("normal", 0, 2929, 11030, 426, [0, 0, 0, 0]),
                ("pause", 140, 3055, 140693, 635, [7, 6, 4, 0])):
            trace = json.loads((folder / f"{name}.json").read_bytes())
            stats = check(trace)
            self.assertNotIn(trace["run"], runs)
            runs.add(trace["run"])
            self.assertEqual((trace["path"], trace["pause_ms"]), ("tagged", pause))
            self.assertEqual((stats["offered"], stats["sent"], stats["received"]), (500, 500, 500))
            self.assertEqual((stats["rejected"], stats["duplicates"], stats["reordered"]), (0, 0, 0))
            self.assertEqual((stats["read_lag_us"]["p95"], stats["read_lag_us"]["max"]), (lag95, worst))
            self.assertEqual(stats["spacing_error_us"]["p95"], spacing95)
            if pause:
                self.assertEqual(trace["rx"]["pause"], [3320597, 3460715])
            for delay, expected in zip((20, 40, 80, 160), late):
                row = stats["playout_ms"][str(delay)]
                self.assertEqual((row["late"], row["gap_samples"]), (expected, expected * SAMPLES))
                missed = [seq for seq, t in trace["rx"]["events"] if t >= seq * PERIOD + delay * 1000]
                self.assertEqual(missed, list(range(166, 166 + expected)))

    def test_startup(self):
        folder = Path(__file__).parent / "results"
        trace = json.loads((folder / "startup.json").read_bytes())
        stats = check(trace)
        self.assertEqual((trace["path"], trace["pause_ms"]), ("tagged", 0))
        self.assertEqual((stats["offered"], stats["sent"], stats["received"]), (1750, 1750, 1265))
        self.assertEqual((stats["read_lag_us"]["p95"], stats["read_lag_us"]["max"]), (691923, 1843067))
        self.assertEqual(stats["spacing_error_us"]["p95"], 19811)
        self.assertEqual(trace["rx"]["events"][0], [471, 11263491])
        self.assertEqual([seq for seq, stamp in trace["rx"]["events"]],
                         list(range(471, 550)) + list(range(564, 1750)))
        for delay, late in zip((20, 40, 80, 160), (84, 83, 81, 79)):
            row = stats["playout_ms"][str(delay)]
            self.assertEqual((row["late"], row["longest_gap_ms"]), (late, (485 + late) * 20))
        self.assertEqual([seq for seq, t in trace["rx"]["events"] if t < seq * PERIOD + 160000],
                         list(range(564, 1750)))

        self.assert_control("startup", lead=4, hold_us=9665854)

    def test_live_interruption(self):
        folder = Path(__file__).parent / "results"
        trace = json.loads((folder / "live.json").read_bytes())
        stats = check(trace)
        self.assertEqual((trace["path"], trace["pause_ms"]), ("tagged", 0))
        self.assertEqual((stats["offered"], stats["sent"], stats["received"]), (1750, 1750, 1164))
        self.assertEqual((stats["skipped"], stats["send_errors"], stats["missing"]), (0, 0, 586))
        self.assertEqual((stats["read_lag_us"]["p95"], stats["read_lag_us"]["max"]), (10837, 15298))
        self.assertEqual(stats["spacing_error_us"]["p95"], 1385)
        self.assertEqual(max(t - n * PERIOD for n, (t, _) in enumerate(trace["tx"]["events"])), 2741)

        # Every send was accepted. Check the entire missing interval plus
        # isolated misses after recovery, through the final scheduled block.
        singles = {1177, 1202, 1227, 1252, 1277, 1403, 1428, 1453, 1478, 1693}
        expected = list(range(591)) + [seq for seq in range(1167, 1750) if seq not in singles]
        self.assertEqual([seq for seq, _ in trace["rx"]["events"]], expected)
        self.assertEqual(trace["rx"]["events"][590:592], [[590, 11802963], [1167, 23353130]])
        for row in stats["playout_ms"].values():
            self.assertEqual(row, dict(played=1164, late=0, gap_samples=187520, longest_gap_ms=11520))
        self.assert_control("live", lead=15, hold_us=9666336)

    def assert_control(self, name, lead, hold_us):
        folder = Path(__file__).parent / "results"
        usb = (folder / f"{name}-usb.txt").read_text().splitlines()
        events = (folder / f"{name}-events.txt").read_text().splitlines()
        selected = [line for line in usb if not line.startswith(("ap ", "sta "))]
        self.assertEqual(selected, [
            "pair connected freq=9080", f"traffic begin lead_seconds={lead}", "withdrawing AP",
            "pair disconnected", "offline begin seconds=8", "pair disconnected",
            f"offline end us={hold_us}", "pair connected freq=9080", "pair idle"])
        self.assertEqual([line.split(maxsplit=1)[1] for line in events],
                         selected + ["probe finished status=0", "control finished status=0"])
        times = [float(line.split()[0]) for line in events]
        self.assertEqual(times, sorted(times))
        self.assertAlmostEqual(times[2] - times[1], lead, delta=0.05)
        self.assertGreaterEqual(times[6] - times[4], 8)
        self.assertAlmostEqual(times[6] - times[4], hold_us / 1_000_000, delta=0.05)

    def test_loopback(self):
        before = run.now()
        result = subprocess.run([sys.executable, "-B", str(Path(run.__file__)), "--loopback",
                                 "--seconds", "2", "--pause-ms", "140", "--with-origin"],
                                stdout=subprocess.PIPE, check=True, timeout=20)
        trace = json.loads(result.stdout)
        self.assertLess(before, trace["origin_us"])
        self.assertLess(trace["origin_us"] + trace["rx"]["stop"], run.now())
        stats = check(trace)
        self.assertEqual(stats["offered"], 100)
        self.assertGreater(stats["received"], 0)
        self.assertGreaterEqual(stats["pause_us"], 140000)
        for delay in stats["playout_ms"].values():
            self.assertEqual(delay["played"] + delay["late"], stats["received"])
            self.assertEqual(delay["gap_samples"], (100 - delay["played"]) * 320)


if __name__ == "__main__":
    unittest.main()
