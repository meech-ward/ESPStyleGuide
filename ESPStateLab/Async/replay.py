"""Check consecutive timing rows against the measured firmware."""
import argparse
import hashlib
from pathlib import Path
import re
from statistics import median

images = {
    "esp32c6": "551fac4c06a4c873747c436b13f4c3f0d9a29dadf904c46fc6bda89850c40dd8",
    "esp32s3": "eff0da9272acb1642663aaf780e773c3d11a9f7cacf2e1180e4f03038bd0d8a8",
}


# Fixed recordings in the measurement table. An explicit --elf selects a new
# capture and verifies the workload without requiring a historical timing.
# Each row in these two recordings had the same integer totals.
recorded = {
    #            first batch, count, direct µs, suspended µs
    "esp32c6": (13, 9, 9787, 53949),
    "esp32s3": (3, 10, 10890, 65491),
}


def replay(path, chip, digest, *, archived=True):
    pattern = re.compile(
        rf"ASYNC sdk=v6\.1\.1 chip={chip} elf={digest} batch=([1-9]\d*) runs=4096 "
        r"direct=8 suspended=4 frame=60 alloc=4114 free=4114 peak=1 "
        r"direct_us=([1-9]\d*) suspended_us=([1-9]\d*) heap_ok=1 result=PASS"
    )
    start, count, direct_us, suspended_us = recorded[chip]
    direct, suspended = [], []
    previous = None
    for index, line in enumerate(path.read_text().splitlines(), 1):
        row = pattern.fullmatch(line)
        if not row:
            raise SystemExit(f"{path}:{index} unexpected row")
        batch, first, second = map(int, row.groups())
        if previous is not None and batch != previous + 1:
            raise SystemExit(f"{path}:{index} expected batch {previous + 1}")
        if archived and (batch != start + index - 1 or (first, second) != (direct_us, suspended_us)):
            raise SystemExit(f"{path}:{index} recorded batch or measured totals changed")
        previous = batch
        direct.append(first / 4096)
        suspended.append(second / 4096)
    if archived and len(direct) != count:
        raise SystemExit(f"{path} expected {count} recorded batches")
    if len(direct) < 3:
        raise SystemExit(f"{path} requires at least three batches")
    print(f"{chip} batches={len(direct)} median us/run "
          f"direct={median(direct):.3f} suspended={median(suspended):.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("chip", choices=images)
    parser.add_argument("path", type=Path)
    parser.add_argument("--elf", type=Path, help="Verify a fresh capture against this build")
    args = parser.parse_args()
    digest = hashlib.sha256(args.elf.read_bytes()).hexdigest() if args.elf else images[args.chip]
    replay(args.path, args.chip, digest, archived=args.elf is None)
