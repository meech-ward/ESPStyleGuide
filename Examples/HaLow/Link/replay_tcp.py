#!/usr/bin/env python3
"""Replay one completed pair.py TCP exercise. Use station times through ACK and EOF."""

import argparse
import json
from pathlib import Path
from statistics import median
import sys

from replay_pair import Pair, require


PAYLOAD = 262144


def check(log, rounds, images, restart=False):
    require((3 if restart else 1) <= rounds <= 25, "Invalid round count")
    pair = Pair(log, images)
    pair.start()

    def ap_up():
        pair.take("ap", r"LINK up=1 ms=[1-9]\d*")
        ip, _ = pair.take("ap", r"WIFI ip=192\.0\.2\.1")
        return ip

    ip = ap_up()
    join, _ = pair.take("station", "TEST join")
    require(join == ip + 1, "Station must start when AP reports its IP")
    _, up = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
    pair.take("station", r"WIFI ip=192\.0\.2\.2")

    stack = {"ap": 8192, "station": 8192}
    runs = set()

    def transfer(role, partial=False):
        # The interrupted S3 sender reports newlib ECONNABORTED (113).
        # Its byte count is local progress and never earns throughput credit.
        error = 113 if partial else 0
        line, end = pair.take(role, rf"TCP END role={role} run=(0|[1-9]\d*) bytes=([1-9]\d*) "
                              rf"expected={PAYLOAD} elapsed_us=([1-9]\d*) error={error}")
        run, count, duration = map(int, end.groups())
        require(line > join and run <= 0xffffffff, f"Invalid run at line {line}")
        require(count < PAYLOAD if partial else count == PAYLOAD, f"Wrong byte count at line {line}")
        require(duration < 30_000_000, f"Overdue transfer at line {line}")
        if role == "station":
            require(run not in runs, f"Reused run ID at line {line}")
            runs.add(run)
        report, usage = pair.take(role, rf"LINK tcp={error} stack=([1-9]\d*) free=[1-9]\d*")
        require(int(usage[1]) <= stack[role], f"Invalid stack watermark at line {report}")
        stack[role] = int(usage[1])
        return line, run, duration, report

    elapsed = []
    last = join
    for index in range(rounds):
        if restart and index == 1:
            reset, _ = pair.boot("ap")
            require(reset == last + 1 and pair.times[reset] - pair.times[last] >= 3_000_000,
                    "Wrong AP interruption point")
            stack["ap"] = 8192
            failed, _, _, _ = transfer("station", partial=True)
            lost, down = pair.take("station", r"LINK up=0 ms=([1-9]\d*)")
            rejoin, _ = pair.take("ap", "TEST rejoin")
            require(pair.times[rejoin] - pair.times[reset] > 8_000_000, "AP rejoined too soon")
            ip = ap_up()
            back, recovered = pair.take("station", r"LINK up=1 ms=([1-9]\d*)")
            require(reset < failed < lost < rejoin < ip < back and int(up[1]) < int(down[1]) < int(recovered[1]),
                    "Missing outage or recovery")
        _, ap_run, _, ap_last = transfer("ap")
        _, station_run, duration, station_last = transfer("station")
        require(ap_run == station_run, f"Unpaired or reordered run at line {station_last}")
        elapsed.append(duration)
        last = max(ap_last, station_last)
    pair.finish(last)
    return elapsed


def summary(elapsed):
    # Sum payload once per acknowledged run. USB timestamps include the
    # inter-run sleep and serial buffering, so they cannot measure throughput.
    rates = [8 * PAYLOAD / duration for duration in elapsed]
    total = PAYLOAD * len(elapsed)
    return (f"TCP rounds={len(rates)} bytes={total} elapsed_us={sum(elapsed)} "
            f"total_mbps={8 * total / sum(elapsed):.3f} min_mbps={min(rates):.3f} "
            f"max_mbps={max(rates):.3f} median_mbps={median(rates):.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--rounds", type=int, required=True)
    parser.add_argument("--restart", action="store_true",
                        help="Require one aborted attempt and AP recovery after the first round")
    args = parser.parse_args()
    try:
        times = check(args.log.read_text(encoding="ascii"), args.rounds,
                      json.loads(args.images.read_text(encoding="utf-8")), args.restart)
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"{args.log} failed replay: {error}")
    print(summary(times) + (" interrupted=1" if args.restart else ""))
