"""Reconstruct each direction and the controlled signal comparison from device records."""
from pathlib import Path
import re
from statistics import median
import unittest

from verify import pair, read, verify

ROOT = Path(__file__).resolve().parent


def elf(path):
    digest, = [r.split()[0] for r in read(ROOT / "images.sha256") if r.endswith("  " + path)]
    return digest


def spread(values):
    return f"{min(values)}/{median(values):g}/{max(values)}"


class Archive(unittest.TestCase):
    def test_trials(self):
        tx = elf("../Pair/.build/c6-header/esp32c6/wio_pair.elf")
        awake = elf("../Pair/.build/s3-b2b/esp32s3/wio_pair.elf")
        sleep = elf(".build/s3-b2b/esp32s3/wio_packet_wake.elf")
        seen = set()
        for mode in ("awake", "normal", "auto", "drop", "mismatch"):
            levels, latencies, tails = [], [], []
            for i in range(1, 2 if mode in ("drop", "mismatch") else 4):
                folder = ROOT / "results" / f"{mode}-{i}"
                sent = read(folder / "esp32c6.txt")
                received = read(folder / "esp32s3.txt")
                if mode == "awake":
                    pair.replay.verify_pair("normal", sent, received, tx, awake)
                else:
                    elapsed = verify(mode, sent, received, tx, sleep)
                    tails.append(elapsed[-1])
                run = sent[1].split()[-1]
                self.assertNotIn(run, seen)
                seen.add(run)
                levels.extend(int(m[1]) for line in received
                              if (m := re.search(r"^PAIR deliver .* rssi=(-?\d+) ", line)))
                latencies.extend(int(m[1]) for line in sent
                                 if (m := re.search(r"^PAIR ack .* ms=(\d+) ", line)))
            if mode in ("awake", "normal", "auto"):
                self.assertEqual((len(levels), len(latencies)), (24, 24))
                print(f"{mode} n=24 S3_rssi_dbm={spread(levels)} C6_ack_ms={spread(latencies)}")
            if tails:
                print(f"{mode} final timeout us={tails}")
        self.assertEqual(len(seen), 11)


if __name__ == "__main__":
    unittest.main()
