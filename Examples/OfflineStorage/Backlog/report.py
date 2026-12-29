"""Verify one full flash ring draining alongside fresh Room Monitor conversions."""
import argparse
from bisect import bisect_left
from collections import defaultdict, deque
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "RoomMonitor")]
from Delivery.replay import REJECTED, SAMPLE, SEND, STATUS, STORE, monitor, receiver, require
from Trial.report import stats

CAPACITY = 3969


def parse_preload(lines):
    require(len(lines) == 2, "expected one preload confirmation")
    ready = re.fullmatch(r"PRELOAD ready elf=([0-9a-f]{64}) destination=([0-9a-f]{16})", lines[0])
    done = re.fullmatch(r"PRELOAD complete boot=([0-9a-f]{16}) count=3969 depth=3969 us=([1-9]\d*)", lines[1])
    require(ready and int(ready[2], 16) and done and int(done[1], 16), "invalid preload identity or result")
    return dict(boot=done[1], elf=ready[1], destination=ready[2], us=int(done[2]))


def measurements(lines):
    positions, times, heaps, releases, empty = [], [], [], [], []
    stacks = dict(sampler=[], storage=[], upload=[])
    costs = dict(saved=[], released=[], send=[])
    rejected = queued_before_ack = 0
    before_ack = first_saved = None
    for pos, line in enumerate(lines):
        if row := SAMPLE.fullmatch(line):
            positions.append(pos)
            times.append(int(row[2]))
            # Five events fit in the inbox, plus one already held by storage.
            require(len(times) - len(costs["saved"]) - rejected <= 6, "too many queued offers for the inbox")
            stacks["sampler"].append(int(row[9]))
            heaps.append(int(row[10]))
        elif REJECTED.fullmatch(line):
            rejected += 1
        elif row := STORE.fullmatch(line):
            costs[row[1]].append(int(row[5]))
            stacks["storage"].append(int(row[6]))
            if row[1] == "released":
                # ROOM prints after enqueue and ACK prints before enqueue
                # on the same FIFO. A receipt cannot overtake these offers.
                require(len(costs["saved"]) + rejected >= queued_before_ack, "receipt overtook a queued offer")
                releases.append(pos)
                if int(row[4]) == 0:
                    empty.append(pos)
            elif first_saved is None:
                first_saved = int(row[3])
        elif row := SEND.fullmatch(line):
            costs["send"].append(int(row[4]))
            stacks["upload"].append(int(row[5]))
            if row[3] == "ack":
                queued_before_ack = len(times)
                if before_ack is None:
                    before_ack = rejected
        elif row := STATUS.fullmatch(line):
            stacks.setdefault("station", []).append(int(row[2]))
    require(before_ack is not None and before_ack >= 6, "expected six or more full rejections before the first ACK")

    # Releases have no timestamps. Give the neighboring live sampler stamps
    # in USB order. A final release can lack a following conversion.
    def bracket(pos):
        i = bisect_left(positions, pos)
        return [times[i - 1], times[i] if i < len(times) else None]

    first = bracket(releases[0])
    last_seed = bracket(releases[CAPACITY - 1])
    first_empty = bracket(empty[0])

    def since_first(end):
        lower = max(0, end[0] - first[1]) if first[1] is not None else 0
        return [lower, end[1] - first[0] if end[1] is not None else None]

    gaps = [b - a for a, b in zip(times, times[1:])]
    return dict(live_conversions=len(times), live_rejected=rejected, rejected_before_ack=before_ack,
                first_live_saved=first_saved, empty_releases=len(empty),
                release_ms=dict(first=first, last_seed=last_seed, first_empty=first_empty, last=bracket(releases[-1]),
                                first_to_last_seed=since_first(last_seed), first_to_empty=since_first(first_empty)),
                span_ms=times[-1] - times[0], gap_ms=stats(gaps), longest_gap_ending_at=gaps.index(max(gaps)) + 2,
                stale_gap_ending_at=[seq for seq, gap in enumerate(gaps, 2) if gap >= 12_000],
                minimum_stack_bytes={name: min(values) for name, values in stacks.items()},
                running_minimum_internal_heap_bytes=dict(first=heaps[0], last=heaps[-1]),
                latency_us={name: dict(stats(values), total=sum(values)) for name, values in costs.items()})


def report(folder, seed):
    require(re.fullmatch(r"[0-9a-f]{16}", seed) and int(seed, 16), "invalid preload boot")
    require([p.name for p in folder.glob("*.txt") if p.stem.isdecimal()] == ["01.txt"], "expected only 01.txt")
    digest = sha256()

    def read(name):
        data = (folder / name).read_bytes()
        digest.update(f"{name} {len(data)}\n".encode())
        digest.update(data)
        return data.decode("ascii").splitlines()

    # Independent reconstruction of Preload/main/preload.hpp. These stamps
    # are fixture inputs and never enter the sensor's interval measurements.
    readings = {(seed, i): (5000 * i, 400 + i % 700, 20000 + i % 1000, 40000 + i % 5000)
                for i in range(1, CAPACITY + 1)}
    lines = read("01.txt")
    pending, attempts = deque(readings), defaultdict(list)
    boot = monitor(lines, pending, readings, attempts, allow_full=True)
    require(boot["boot"] != seed and boot["capacity"] == CAPACITY, "wrong live identity or ring capacity")
    require(boot["saved"] and not pending, "expected live saves and complete drain")
    observed = measurements(lines)
    rows, server = csv.reader(read("readings.csv")), read("server.txt")
    result = receiver(rows, server, readings, attempts)
    first = f"ARCHIVE boot={seed} seq=1 effect="
    require(server[:2] == [first + "stored", first + "repeat"] and "transport" in attempts[seed, 1],
            "missing lost first reply and identical retry")
    preload = None
    if (folder / "preload.txt").exists():
        preload = parse_preload(read("preload.txt"))
        require(preload["boot"] == seed, "wrong preload boot")
    sends = sum(boot["sends"].values())
    delivery = dict(capture_sha256=digest.hexdigest(), readings=len(readings), released=boot["released"],
                    max_depth=boot["max_depth"], sends=sends, retries=sends - len(readings),
                    receiver=result, boots=[boot])
    return dict(seed=seed, synthetic=CAPACITY, preload=preload, delivery=delivery, **observed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seed", required=True, help="16 lowercase hex digits from PRELOAD complete")
    parser.add_argument("--check", type=Path, help="compare against a saved JSON report")
    args = parser.parse_args()
    try:
        result = report(args.folder, args.seed)
        if args.check:
            require(result == json.loads(args.check.read_text()), "capture or results changed")
            print(f"Verified {result['synthetic']} preload rows and {result['live_conversions']} live conversions.")
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(f"Cannot verify backlog. {error}")
