"""Reconcile one drained boot. Add --hours 12 to require the scheduled interruption trial."""
import argparse
from bisect import bisect_left
import csv
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "RoomMonitor")]
from Delivery.replay import SEND, STORE, replay, require
from Trial.report import SAMPLE, stats

HOUR = 3_600_000
FRESH = 12_000
STATUS = re.compile(r"WIFI status=ESP_OK rssi=-?\d+ heap=(\d+) stack=(\d+)")
LOSS = re.compile(r"WIFI disconnected reason=(\d+)(?: rssi=-?\d+)?")


def latency(values):
    # Equal numbers of observations in USB order. Even a short run shows the endpoints.
    n = max(1, len(values) // 10)
    require(min(values) > 0, "invalid operation timing")
    return dict(all=stats(values), first_tenth=stats(values[:n]), last_tenth=stats(values[-n:]))


def outages(lines, positions, times, drains):
    # A lease and a release have no clock of their own. Bracket them with
    # neighboring conversion timestamps. Two events can share an interval.
    def elapsed(first, last):
        a, b = bisect_left(positions, first), bisect_left(positions, last)
        if a == 0 or b == len(times):
            return None
        return [max(0, times[b - 1] - times[a]), times[b] - times[a - 1]]

    setup = ["TIME OK", "WIFI lease", "ROOM HTTP status=0 port=80", "WIFI source=ok"]
    require(all(lines.count(s) == 1 for s in setup if s != "WIFI lease") and "WIFI lease" in lines,
            "missing or repeated setup")
    steps = [lines.index(s) for s in setup]
    require(steps == sorted(steps), "out-of-order setup")
    events = []
    lease = down = command = None
    for i, line in enumerate(lines):
        if line == "WIFI drop=ESP_OK":
            # The event callback may print before or after the USB command returns.
            require(lease is not None and command is None, "unexpected drop confirmation")
            command = i
        elif lost := LOSS.fullmatch(line):
            if down is None and lease is not None:
                down, reason = i, int(lost[1])
        elif line == "WIFI lease":
            if down is not None:
                trigger = bisect_left(positions, down)
                drained = next((seq for seq, pos in drains.items() if pos > i), None)
                require(trigger and drained, "missing samples around disconnect or recovery")
                if command is not None:
                    require(reason == 8 and trigger in drains and
                            lease < drains[trigger] < min(command, down),
                            "deliberate disconnect requires an empty queue")
                    require(not any(s.startswith("SEND ") for s in lines[down:i]), "send while disconnected")
                saves = sum(row.startswith("STORE saved ") for row in lines[down:i])
                events.append(dict(deliberate=command is not None, reason=reason, after_seq=trigger,
                                   after_ms=times[trigger - 1] - times[0],
                                   offline_conversions=bisect_left(positions, i) - trigger, saves_while_disconnected=saves,
                                   disconnect_to_lease_ms=elapsed(down, i),
                                   first_empty_release=drained, lease_to_empty_ms=elapsed(i, drains[drained])))
            else:
                require(command is None, "drop without disconnect")
            lease, down, command = i, None, None
        elif line.startswith("WIFI ") and line != "WIFI source=ok" and not STATUS.fullmatch(line):
            raise ValueError("unexpected Wi-Fi event")
    require(lease is not None and down is None and command is None, "missing lease or incomplete recovery")
    return events


def validate(hours, duration, events, stale):
    require(hours == 12 and duration >= hours * HOUR, "need twelve hours from first to last conversion")
    require(not stale, "gap reached the 12 s freshness limit")
    planned = [event for event in events if event["deliberate"]]
    require(len(planned) == hours, "expected twelve deliberate interruptions")
    for hour, event in enumerate(planned):
        offset = event["after_ms"] - (hour * HOUR + 60_000)
        require(0 <= offset <= 120_000, f"wrong interruption time at hour {hour}")
        # Both commands print the same confirmation. Verify the observed delay,
        # allowing for the time required to reacquire a lease after each hold.
        span = event["disconnect_to_lease_ms"]
        require(span and event["lease_to_empty_ms"], "missing recovery timing")
        require((span[1] >= 600_000) == (hour in (0, 6)), f"wrong hold duration at hour {hour}")
        if hour in (0, 6):
            require(event["offline_conversions"] and event["saves_while_disconnected"],
                    "no local work observed during hold")


def live_heap(times, positions, drains, events, observations, hours):
    if not hours and not observations:
        return None  # Earlier captures did not poll STATUS.
    # Reconstruct eligible polls from Schedule. Holds skip polls, and a
    # missing USB reply does not move the next poll earlier.
    end = hours * HOUR if hours else times[-1] - times[0] + 1
    drops = {e["after_seq"] for e in events if e["deliberate"]}
    expected, observed = [], []
    due = 0
    for seq, pos in drains.items():
        ms = times[seq - 1] - times[0]
        if ms >= end:
            break
        if ms < due or seq in drops or pos < positions[seq - 1] or (seq < len(times) and pos > positions[seq]):
            continue
        due = ms + 60_000
        expected.append(ms // HOUR)
        if seq in observations:
            observed.append((ms // HOUR, observations[seq]))
    require(len(observed) == len(observations), "STATUS outside scheduled empty-queue polls")
    bins = range((end + HOUR - 1) // HOUR)
    counts = [sum(h == i for h, _ in observed) for i in bins]
    require(not hours or all(counts), "missing STATUS observations for a full hour")
    first = stats([heap for h, heap in observed if h == 0])
    last = stats([heap for h, heap in observed if h == bins[-1]])
    return dict(expected_by_hour=[expected.count(i) for i in bins], paired_by_hour=counts,
                paired=len(observed), missing=len(expected) - len(observed),
                first_hour=first, last_hour=last,
                median_change=last["median"] - first["median"] if first and last else None)


def report(folder, hours=None):
    result = replay(folder)
    require(len(result["boots"]) == 1, "expected one boot")
    boot = result["boots"][0]
    lines = (folder / "01.txt").read_text().splitlines()
    require(boot["capacity"] == 3969, "expected Room Monitor flash ring")
    positions, times, heaps, drains, observations = [], [], [], {}, {}
    costs = dict(saved=[], released=[], send=[])
    stacks = dict(sampler=[], storage=[], upload=[])
    for pos, line in enumerate(lines):
        if row := SAMPLE.fullmatch(line):
            positions.append(pos)
            times.append(int(row[2]))
            heaps.append(int(row[11]))
            stacks["sampler"].append(int(row[10]))
        elif row := STORE.fullmatch(line):
            costs[row[1]].append(int(row[5]))
            stacks["storage"].append(int(row[6]))
            if row[1] == "released" and int(row[4]) == 0:
                drains[int(row[3])] = pos
        elif row := SEND.fullmatch(line):
            costs["send"].append(int(row[4]))
            stacks["upload"].append(int(row[5]))
        elif row := STATUS.fullmatch(line):
            seq = next(reversed(drains), None)
            heap, stack = map(int, row.groups())
            require(seq and seq not in observations and heap > 0 and 0 < stack <= 4096,
                    "invalid or duplicate STATUS after empty release")
            observations[seq] = heap
            stacks.setdefault("station", []).append(stack)
    require(len(times) == result["readings"] >= 2, "expected at least two conversions")
    require(all(0 < b <= a for a, b in zip(heaps, heaps[1:])), "invalid running heap minimum")
    for task, limit in dict(sampler=5120, storage=4096, upload=8192).items():
        require(0 < min(stacks[task]) <= max(stacks[task]) <= limit, f"invalid {task} stack")
    gaps = [b - a for a, b in zip(times, times[1:])]
    stale = [seq for seq, gap in enumerate(gaps, 2) if gap >= FRESH]
    duration = times[-1] - times[0]
    events = outages(lines, positions, times, drains)
    if hours is not None:
        validate(hours, duration, events, stale)
    return dict(delivery=result, span_ms=duration, gap_ms=stats(gaps),
                longest_gap_ending_at=gaps.index(max(gaps)) + 2, stale_gap_ending_at=stale,
                minimum_stack_bytes={name: min(values) for name, values in stacks.items()},
                running_minimum_internal_heap_bytes=dict(first=heaps[0], last=heaps[-1]),
                live_heap_bytes=live_heap(times, positions, drains, events, observations, hours),
                peak_depth_percent=round(100 * boot["max_depth"] / boot["capacity"], 2),
                latency_us={name: latency(values) for name, values in costs.items()}, outages=events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="export from Delivery/export.py")
    parser.add_argument("--hours", type=int, choices=[12])
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.folder, args.hours), indent=2))
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(f"Cannot verify endurance run. {error}")
