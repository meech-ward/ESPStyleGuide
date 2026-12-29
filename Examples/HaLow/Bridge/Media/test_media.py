from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from replay import due, extract, inspect, NULL, RATES
from run import header, HEADER

HERE = Path(__file__).resolve().parent


def recorded(rate):
    return json.loads((HERE / "results" / f"radio-{rate}.json").read_bytes())


class Media(unittest.TestCase):
    def test_clock_and_wrap(self):
        self.assertEqual(due(25, 1600), 164500)
        self.assertEqual(HEADER.unpack(header(25, 1600, 65530)), (128, 33, 19, 80335, 65530))

    def test_end_to_end(self):
        # Includes a partial final datagram.
        payload = (b"\x47" + bytes(187)) * 90
        output = subprocess.check_output([sys.executable, "-B", str(HERE / "run.py"),
                                          "--loopback", "--kbps", "600"], input=payload, timeout=18)
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder) / "capture"
            capture.write_bytes(output)
            trace = extract(capture, Path(folder) / "full.ts")
            self.assertEqual((Path(folder) / "full.ts").read_bytes(), payload)
            self.assertEqual(trace["stats"]["received"], 13)
            self.assertEqual(trace["received"], sha256(payload).hexdigest())
            capture.write_bytes(output[:-1] + b"\x01")
            with self.assertRaises(ValueError):
                extract(capture, Path(folder) / "tampered.ts")

    def test_deadline(self):
        program = (b"\x47" + bytes(187)) * 8
        digest = sha256(program).hexdigest()
        trace = dict(format=1, network="loopback", kbps=1600, bytes=len(program),
                     original=digest, received=digest, tx_us=[0, 6580],
                     rx=[[0, 40000], [1, 46581]])
        trace["stats"] = inspect(trace)
        self.assertEqual(trace["stats"]["late"]["40"], 1)
        with tempfile.TemporaryDirectory() as folder:
            capture, movie = Path(folder) / "capture", Path(folder) / "movie.ts"
            capture.write_bytes(json.dumps(trace).encode() + b"\n" + program)
            extract(capture, movie, 40)
            self.assertEqual(movie.read_bytes(), program[:-188] + NULL[:188])

    def test_mutations(self):
        base = recorded(1600)
        for key, index, value in [("tx_us", 5, -1), ("rx", 5, [1, 0]), ("rx", 0, [9000, 10])]:
            trace = deepcopy(base)
            trace[key][index] = value
            with self.assertRaises(ValueError):
                inspect(trace)
        base["received"] = "0" * 64
        with self.assertRaises(ValueError):
            inspect(base)

    def test_measurements(self):
        for rate, sent, missing, reordered in zip(RATES, (688, 1827, 3653, 5932, 8213),
                                                   (0, 0, 0, 1, 2249), (0, 0, 0, 2, 3)):
            trace = recorded(rate)
            self.assertEqual((trace["kbps"], trace["network"]), (rate, "ethernet"))
            summary = inspect(trace)
            self.assertEqual(summary, trace["stats"])
            self.assertEqual((summary["sent"], summary["missing"], summary["reordered"]),
                             (sent, missing, reordered))
        # A missing packet of transport padding is still a missing packet.
        self.assertTrue(recorded(5200)["stats"]["identical"])
        self.assertFalse(recorded(7200)["stats"]["identical"])


if __name__ == "__main__":
    unittest.main()
