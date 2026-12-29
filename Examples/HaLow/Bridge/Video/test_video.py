from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from replay import check, latency, summarize

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / "results" / (name + ".json")).read_bytes())


class Traffic(unittest.TestCase):
    def test_loopback(self):
        for path in ("shared", "split"):
            result = subprocess.check_output([
                sys.executable, "-B", str(HERE / "run.py"), "--loopback", "--path", path,
                "--kib", "12", "--credits", "1", "--seconds", "1",
            ], timeout=25)
            trace = json.loads(result)
            self.assertEqual(check(trace)["commands"], 20)
            self.assertEqual(trace["network"], "loopback")

    def test_budget_is_inclusive(self):
        self.assertEqual(latency([100000] * 19 + [100001]),
                         dict(p95=100000, maximum=100001, over_100ms=1))

    def test_requires_all_ticks(self):
        for field in ("frames", "commands"):
            trace = read("v-a-12-8-shared")
            trace[field].pop()
            with self.assertRaises(ValueError):
                summarize(trace)

    def test_order_and_accounting(self):
        original = read("v-a-12-8-shared")
        for where, value in [(0, 14), (1, 0), (2, 0), (3, 0), (3, True)]:
            trial = deepcopy(original)
            trial["commands"][11][where] = value
            with self.assertRaises(ValueError):
                summarize(trial)
        original["frames"][0] = original["frames"][0][:2]
        with self.assertRaises(ValueError):
            summarize(original)

    def test_inflight_limit(self):
        trace = read("v-a-40-8-shared")
        trace["credits"] = 1
        with self.assertRaises(ValueError):
            summarize(trace)

    def test_ack_order_across_shared_lanes(self):
        trace = read("v-a-12-8-shared")
        trace["frames"][0][-1] = trace["commands"][0][-1] + 1
        with self.assertRaises(ValueError):
            summarize(trace)

    def test_overlapping_blocks_only(self):
        trace = read("mix-a-12-8-shared")
        self.assertEqual(check(trace)["audio"]["blocks"], 400)
        trace["offset_us"] = 3_000_001
        with self.assertRaises(ValueError):
            summarize(trace)

    def test_rescore_audio_and_commands(self):
        trace = read("mix-a-12-8-shared")
        trace["audio"]["rx"]["events"].pop()
        with self.assertRaises(ValueError):
            summarize(trace)
        trace = read("v-a-40-8-shared")
        trace["stats"]["command_us"]["over_100ms"] = 0
        with self.assertRaises(ValueError):
            check(trace)


if __name__ == "__main__":
    unittest.main()
