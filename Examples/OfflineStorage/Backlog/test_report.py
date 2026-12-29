"""Reconcile a simulated full load, then change one observation at a time."""
from collections import defaultdict, deque
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from report import monitor, parse_preload, report

SEED, LIVE = "000000000000000a", "000000000000000b"
COST = "us=123 stack=2048"


def sample(i):
    ms = 5000 * i if i < 8 else 47000
    return (f"ROOM seq={i} ms={ms} ppm=500 temp_mc=-125 rh_milli=17000 "
            "rev=1 limit=900 streak=0 archive=queued stack=3000 minimum=200000")


def refusal(i):
    return f"STORE rejected boot={LIVE} seq={i} reason=full"


def fixture():
    device = [f"ROOM boot={LIVE} storage=0 station=0 elf={'1' * 64}", "STORE ready depth=3969 capacity=3969",
              "TIME OK", "WIFI lease", "ROOM HTTP status=0 port=80", "BLE connected", "BLE down reason=531"]
    for i in range(1, 7):
        device.extend([sample(i), refusal(i)])
    device.extend(["WIFI source=ok", f"SEND boot={SEED} seq=1 result=transport {COST}"])
    server = [f"ARCHIVE boot={SEED} seq=1 effect=stored"]
    rows = ["boot,sequence,time_ms,ppm,temp_mc,rh_milli"]

    def release(boot, seq, depth, effect="stored"):
        key = f"boot={boot} seq={seq}"
        device.extend([f"SEND {key} result=ack {COST}", f"STORE released {key} depth={depth} {COST}"])
        server.append(f"ARCHIVE {key} effect={effect}")

    release(SEED, 1, 3968, "repeat")
    device.extend(["WIFI status=ESP_OK rssi=-48 heap=193000 stack=2345",
                   f"STORE saved boot={LIVE} seq=7 depth=3969 {COST}", sample(7),
                   "ARCHIVE open tls=-1 flags=0", f"SEND boot={SEED} seq=2 result=transport {COST}"])
    for i in range(1, 3970):
        rows.append(f"{SEED},{i},{5000*i},{400+i%700},{20000+i%1000},{40000+i}")
        if i > 1:
            release(SEED, i, 3970 - i)
    release(LIVE, 7, 0)
    device.extend([sample(8), f"STORE saved boot={LIVE} seq=8 depth=1 {COST}"])
    release(LIVE, 8, 0)
    rows.extend([f"{LIVE},7,35000,500,-125,17000", f"{LIVE},8,47000,500,-125,17000"])
    return {name: "\n".join(data) + "\n"
            for name, data in [("01.txt", device), ("server.txt", server), ("readings.csv", rows)]}


FILES = fixture()


class Backlog(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name, data in FILES.items():
            (self.folder / name).write_text(data)

    def alter(self, name, before, after):
        self.assertIn(before, FILES[name])
        (self.folder / name).write_text(FILES[name].replace(before, after, 1))
        try:
            return report(self.folder, SEED)
        finally:
            (self.folder / name).write_text(FILES[name])

    def test_full_then_live(self):
        result = report(self.folder, SEED)
        self.assertEqual((result["synthetic"], result["live_conversions"], result["live_rejected"],
                          result["first_live_saved"], result["empty_releases"]), (3969, 8, 6, 7, 2))
        delivery = result["delivery"]
        self.assertEqual((delivery["readings"], delivery["max_depth"], delivery["retries"]), (3971, 3969, 2))
        self.assertEqual(delivery["receiver"]["effects"], dict(stored=3971, repeat=1))
        self.assertEqual(result["release_ms"], dict(first=[30000, 35000], last_seed=[35000, 47000],
                         first_empty=[35000, 47000], last=[47000, None], first_to_last_seed=[0, 17000],
                         first_to_empty=[0, 17000]))
        self.assertEqual(result["minimum_stack_bytes"], dict(sampler=3000, storage=2048, upload=2048, station=2345))
        self.assertEqual(result["gap_ms"]["n"], 7)
        self.assertEqual(result["stale_gap_ending_at"], [8])
        self.assertEqual({k: v["n"] for k, v in result["latency_us"].items()}, dict(saved=2, released=3971, send=3973))
        self.assertEqual(result["latency_us"]["released"]["total"], 3971 * 123)

    def test_opt_in_and_task_order(self):
        with self.assertRaisesRegex(ValueError, "unexpected device event"):
            monitor(FILES["01.txt"].splitlines(), deque((SEED, i) for i in range(1, 3970)), {}, defaultdict(list))
        order = sample(1) + "\n" + refusal(1)
        result = self.alter("01.txt", order, refusal(1) + "\n" + sample(1))
        self.assertEqual(result["rejected_before_ack"], 6)
        with self.assertRaisesRegex(ValueError, "impossible full"):
            self.alter("01.txt", order, refusal(1) + "\n" + refusal(2) + "\n" + sample(1))
        # A receipt may still be waiting in the inbox after the ACK prints.
        ack = f"SEND boot={SEED} seq=1 result=ack {COST}"
        data = FILES["01.txt"].replace(refusal(6) + "\n", "").replace(ack, ack + "\n" + refusal(6))
        (self.folder / "01.txt").write_text(data)
        with self.assertRaisesRegex(ValueError, "before the first ACK"):
            report(self.folder, SEED)
        data = FILES["01.txt"].replace(sample(7) + "\n", "").replace(ack, sample(7) + "\n" + ack)
        (self.folder / "01.txt").write_text(data)
        with self.assertRaisesRegex(ValueError, "overtook"):
            report(self.folder, SEED)
        data = FILES["01.txt"].replace(sample(7) + "\n", "")
        backlog = "\n".join(f"{sample(i)}\n{refusal(i)}" for i in range(1, 7))
        overrun = [sample(i) for i in range(1, 8)] + [refusal(i) for i in range(1, 7)]
        (self.folder / "01.txt").write_text(data.replace(backlog, "\n".join(overrun)))
        with self.assertRaisesRegex(ValueError, "inbox"):
            report(self.folder, SEED)

    def test_mismatches(self):
        cases = [
            ("01.txt", refusal(2) + "\n", ""), ("01.txt", refusal(1), refusal(2)),
            ("01.txt", refusal(1), refusal(1).replace(LIVE, SEED)),
            ("01.txt", refusal(6), refusal(6) + "\n" + refusal(6)),
            ("01.txt", refusal(6), refusal(6).replace("full", "error")),
            ("01.txt", "capacity=3969", "capacity=3970"),
            ("01.txt", "depth=3969 capacity", "depth=3968 capacity"),
            ("01.txt", f"STORE saved boot={LIVE} seq=8 depth=1 {COST}", refusal(8)),
            ("01.txt", f"STORE released boot={LIVE} seq=8 depth=0 {COST}\n", ""),
            ("01.txt", f"released boot={SEED} seq=300", f"released boot={SEED} seq=301"),
            ("01.txt", "stack=2345", "stack=0"),
            ("01.txt", "WIFI source=ok", "WIFI source=ok\nARCHIVE open tls=-1 flags=0"),
            ("readings.csv", f"{SEED},700,3500000,400", f"{SEED},700,3500000,401"),
            ("readings.csv", f"{LIVE},7,35000", f"{LIVE},7,35001"),
            ("readings.csv", f"{LIVE},8,", f"{LIVE},1,5000,500,-125,17000\n{LIVE},8,"),
            ("server.txt", f"ARCHIVE boot={SEED} seq=1 effect=repeat\n", ""),
            ("server.txt", f"{SEED} seq=3969", f"{LIVE} seq=7"),
        ]
        for name, before, after in cases:
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                self.alter(name, before, after)

    def test_one_distinct_seed(self):
        for seed in ("0" * 16, "a", "x" * 16, LIVE, "1" * 16):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                report(self.folder, seed)
        (self.folder / "02.txt").write_text("")
        with self.assertRaises(ValueError):
            report(self.folder, SEED)

    def test_preload_identity(self):
        data = (f"PRELOAD ready elf={'a'*64} destination={LIVE}\n"
                f"PRELOAD complete boot={SEED} count=3969 depth=3969 us=12345\n")
        for before, after in [("count=3969", "count=3968"), ("depth=3969", "depth=3968"),
                              ("us=12345", "us=0"), (LIVE, "0"*16), (SEED, "0"*16)]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                parse_preload(data.replace(before, after).splitlines())
        path = self.folder / "preload.txt"
        path.write_text(data.replace(SEED, LIVE))
        with self.assertRaisesRegex(ValueError, "wrong preload boot"):
            report(self.folder, SEED)
        path.write_text(data)
        result = report(self.folder, SEED)
        self.assertEqual(result["preload"], dict(boot=SEED, elf="a"*64, destination=LIVE, us=12345))
        path.write_text(data.rstrip())
        digest = report(self.folder, SEED)["delivery"]["capture_sha256"]
        self.assertNotEqual(result["delivery"]["capture_sha256"], digest)


if __name__ == "__main__":
    unittest.main()
