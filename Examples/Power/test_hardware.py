"""Replay recordings from the C6 running XPB v3.0.0 using the normal reader."""
import base64
from collections import Counter
import gzip
from io import BytesIO
import itertools
import json
from pathlib import Path
import unittest

from powerbread import ACK, CONFIG_SIZE, SAMPLE_SIZE, START, STOP, capture, inspect, readings


RESULTS = Path(__file__).parent / "results"


class ReplayPort(BytesIO):
    def __init__(self, wire):
        super().__init__(wire)
        self.commands = []

    def write(self, data):
        self.commands.append([data.hex(), self.tell()])
        return len(data)


class PowerBreadBench(unittest.TestCase):
    def test_disconnected_load(self):
        for name, duration, longest, a, b in (
            ("zero", 30003, 24, [0, 0], [0, 0]),
            ("idle", 29992, 25, [4.888, 4.936], [3.304, 3.304]),
        ):
            raw = gzip.decompress((RESULTS / (name + ".xpb.gz")).read_bytes())
            report = inspect(raw)
            self.assertEqual((report["frames"], report["duration_ms"], report["largest_gap_ms"]),
                             (3001, duration, longest))
            self.assertEqual(report["A"]["bus_v"], a)
            self.assertEqual(report["B"]["bus_v"], b)
            for channel in ("A", "B"):
                self.assertEqual(report[channel]["configured_mohm"], 50)
            times = [r[-1] for r in readings(raw)]
            gaps = Counter(b - a for a, b in zip(times, times[1:]))
            print(name, "ms between frames", dict(sorted(gaps.items())))

    def test_handshake_sessions(self):
        with gzip.open(RESULTS / "sessions.jsonl.gz", "rt") as file:
            runs = [json.loads(line) for line in file]
        groups = list(itertools.product(("original", "retry"), ("reopen", "same")))
        self.assertEqual([(r["version"], r["port"], r["trial"]) for r in runs],
                         [(v, p, n) for v, p in groups for n in range(1, 21)])
        repeats, failures = Counter(), Counter()
        for row in runs:
            key = row["version"], row["port"]
            wire = base64.b64decode(row["received"], validate=True)
            config = wire[:CONFIG_SIZE]
            repeated = wire[CONFIG_SIZE:].startswith(config)
            if repeated:
                repeats[key] += 1
            port = ReplayPort(wire)
            if row["error"]:
                failures[key] += 1
                self.assertTrue(repeated)
                self.assertEqual(row["error"], "expected one complete type 0x1 frame")
                # The old reader stopped 25 bytes after CONFIG. No complete sample remains.
                self.assertEqual(len(wire), CONFIG_SIZE + SAMPLE_SIZE)
                self.assertEqual(row["writes"], [[START.hex(), 0], [ACK.hex(), CONFIG_SIZE],
                                                 [STOP.hex(), len(wire)]])
                with self.assertRaises(TimeoutError):
                    capture(port, 51)
                continue
            trace = capture(port, 51)
            self.assertEqual(port.commands, row["writes"])
            self.assertEqual(port.tell(), len(wire))
            self.assertEqual(trace, wire[CONFIG_SIZE:] if repeated else wire)
            self.assertEqual(inspect(trace)["frames"], 51)
        self.assertEqual([repeats[g] for g in groups], [4, 3, 3, 6])
        self.assertEqual([failures[g] for g in groups], [4, 3, 0, 0])
        for key in groups:
            print(*key, "completed", 20 - failures[key], "of 20, repeated configs", repeats[key])


if __name__ == "__main__":
    unittest.main()
