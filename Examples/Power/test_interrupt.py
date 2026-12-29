"""Check where the reader closed, which bytes it discarded, and what it kept."""
import base64
import gzip
import itertools
import json
import unittest
from unittest.mock import patch

from interrupt import Interrupted, Recording
from powerbread import ACK, CONFIG_SIZE, SAMPLE_SIZE, START, STOP, capture, configuration, inspect, readings
from test_hardware import RESULTS, ReplayPort


class CutPort(ReplayPort):
    @property
    def is_open(self):
        return not self.closed


def wire(row):
    return base64.b64decode(row["wire"], validate=True)


class Interruptions(unittest.TestCase):
    def partial(self, row, cut):
        self.assertEqual(row["status"], "cut")
        data = wire(row)
        trace = Recording(CutPort(data), cut)
        with self.assertRaises(Interrupted):
            capture(trace, 21)
        self.assertEqual(trace.wire, data)
        self.assertEqual(trace.writes, row["writes"])
        self.assertNotIn(STOP.hex(), [cmd for cmd, _ in trace.writes])
        if cut == "config":
            self.assertEqual(trace.writes, [[START.hex(), 0]])
            configuration(data[-CONFIG_SIZE:])
            return None
        ack, offset = row["writes"][-1]
        self.assertEqual(ack, ACK.hex())
        self.assertEqual(len(data) - offset, 10 * SAMPLE_SIZE + 11)
        self.assertEqual(data[-11:-7], bytes.fromhex("aa550114"))
        return list(readings(data[offset - CONFIG_SIZE:-11]))[-1][-1]

    def complete(self, row, previous):
        data = wire(row)
        port = ReplayPort(data)
        writes = row["writes"]
        # The bytes have no arrival timestamps. Model the retry timer at
        # the recorded second START, then check the actual commands and offsets.
        def clock():
            return 1.6 if writes[1][0] == START.hex() and port.tell() >= writes[1][1] else 0.0

        with patch("powerbread.time.monotonic", side_effect=clock):
            trace = capture(port, 21)
        self.assertEqual(port.commands, writes)
        self.assertEqual(port.tell(), len(data))
        self.assertEqual(trace, data[writes[-2][1] - CONFIG_SIZE:])
        self.assertEqual(inspect(trace)["frames"], 21)
        if previous is not None:
            self.assertGreater(next(readings(trace))[-1], previous)

    def test_reopen(self):
        prefixes, elapsed = [], []
        cases_by_stage = (("initial", 2, 4, 0), ("bounded", 3, 1, 3),
                          ("final", 5, 0, 8), ("repeat", 5, 0, 5))
        for stage, count, expected, starts in cases_by_stage:
            with gzip.open(RESULTS / f"cut-{stage}.jsonl.gz", "rt") as file:
                rows = [json.loads(line) for line in file]
            cases = itertools.product(range(1, count + 1), (0, 600, 1200, 1800), ("sample", "config"))
            self.assertEqual([(r["trial"], r["delay"], r["cut"]) for r in rows], list(cases))
            failures = retries = 0
            for row in rows:
                previous = self.partial(row["first"], row["cut"])
                result = row["second"]
                if result["status"] != "read":
                    failures += 1
                    self.assertEqual(row["cut"], "config")
                    data = wire(result)
                    if stage == "initial":
                        self.assertEqual(result["status"], "no PowerBread configuration after START")
                        self.assertEqual(result["writes"], [[START.hex(), 0], [STOP.hex(), len(data)]])
                        self.assertNotIn(bytes.fromhex("aa55fe09"), data)
                    else:
                        self.assertEqual(stage, "bounded")
                        self.assertEqual(result["status"], "expected one complete type 0x1 frame")
                        configuration(data[:CONFIG_SIZE])
                        self.assertTrue(data[CONFIG_SIZE:].startswith(b"A: "))
                    result = row["retry"]
                    self.assertEqual(result["status"], "read")
                else:
                    self.assertNotIn("retry", row)
                    retries += sum(cmd == START.hex() for cmd, _ in result["writes"]) - 1
                self.complete(result, previous)
                if stage in ("final", "repeat"):
                    elapsed.append(result["ms"])
                    if row["cut"] == "sample":
                        prefix = wire(result).find(bytes.fromhex("aa55fe09"))
                        if prefix:
                            prefixes.append(prefix)
            self.assertEqual(failures, expected)
            self.assertEqual(retries, starts)
            print(stage, "completed", len(rows) - failures, "of", len(rows), "extra STARTs", retries)
        self.assertEqual((len(prefixes), min(prefixes), max(prefixes)), (30, 48, 256))
        self.assertEqual((min(elapsed), max(elapsed)), (225, 2181))


if __name__ == "__main__":
    unittest.main()
