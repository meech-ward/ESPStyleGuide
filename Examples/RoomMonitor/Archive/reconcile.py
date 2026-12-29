"""Compare a single monitor boot, an idle /api snapshot and the receiver's SQLite file."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

BOOT = re.compile(r"ROOM boot=([0-9a-f]{16}) storage=-?\d+ station=0 elf=([0-9a-f]{64})")
SAMPLE = re.compile(
    r"ROOM seq=(\d+) ms=(\d+) ppm=(\d+) temp_mc=(-?\d+) rh_milli=(\d+) "
    r"rev=(\d+) limit=(-?\d+) streak=([012]) archive=(queued|full|no_source|unavailable|changed) "
    r"stack=(\d+) minimum=(\d+)")
FINISH = re.compile(
    r"ARCHIVE seq=(\d+) result=(ack|setup|certificate|transport|busy|refused|bad_reply|retired) "
    r"us=(\d+) minimum=(\d+) stack=(\d+)")
FAULT = re.compile(r"ROOM (?:fault=-?[1-9]\d* retry_ms=2000|invalid conversion=-?[1-9]\d*)")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def reconcile(lines, snapshot, database, elf):
    last = snapshot["sequence"]
    for key in ("sequence", "revision", "queued", "sent", "failed", "dropped", "uptime_ms", "age_ms"):
        require(type(snapshot[key]) is int and snapshot[key] >= 0, f"invalid {key} in /api")
    require(last > 0 and snapshot["queued"] == 0,
            "take /api after sampling begins and the worker drains")
    boot = None
    samples, jobs = {}, {}
    sampler_stack, uploader_stack, upload_us, heap = [], [], [], []
    previous_time, previous_revision, previous_limit = -1, 1, None
    previous_streak = faults = 0
    for number, line in enumerate(lines, 1):
        if line.startswith("ROOM boot="):
            match = BOOT.fullmatch(line)
            require(match and not boot, f"bad boot or reset on line {number}")
            boot, digest = match.groups()
            require(int(boot, 16) and boot == snapshot["boot"] and digest == elf, "wrong boot or build")
        elif line.startswith("ROOM seq="):
            match = SAMPLE.fullmatch(line)
            require(match and boot, f"invalid conversion on line {number}")
            seq, ms, ppm, temp, rh, rev, limit, streak = map(int, match.groups()[:8])
            if seq > last:
                require(len(samples) == last, "later conversion inside snapshot interval")
                continue  # USB capture may extend beyond the independent snapshot.
            require(seq == len(samples) + 1 and ms > previous_time,
                    f"missing, repeated or reordered conversion before {seq}")
            require(ppm <= 65535 and -45000 <= temp <= 130000 and rh <= 100000 and
                    previous_revision <= rev <= snapshot["revision"] and (limit in (-1, 0) or 400 <= limit <= 5000),
                    f"out of range at {seq}")
            require(rev != previous_revision or previous_limit in (None, limit),
                    f"limit changed without an edit at {seq}")
            high = limit > 0 and ppm >= limit
            continued = previous_streak and previous_limit == limit and ms - previous_time < 12000
            expected = (2 if continued else 1) if high else 0
            # Two or more saves can change the limit and restore it between conversions.
            reset_possible = expected == 2 and rev - previous_revision >= 2
            require(streak == expected or (reset_possible and streak == 1), f"inconsistent warning at {seq}")
            previous_time, previous_revision, previous_limit, previous_streak = ms, rev, limit, streak
            samples[seq] = ((ms, ppm, temp, rh), match[9])
            sampler_stack.append(int(match[10]))
            heap.append(int(match[11]))
        elif line.startswith("ARCHIVE seq="):
            match = FINISH.fullmatch(line)
            require(match and boot, f"bad worker result on line {number}")
            seq = int(match[1])
            if seq <= last:
                require(seq not in jobs, f"duplicate final result for {seq}")
                jobs[seq] = match[2]
                upload_us.append(int(match[3]))
                heap.append(int(match[4]))
                uploader_stack.append(int(match[5]))
        elif line.startswith(("ROOM fault=", "ROOM invalid conversion=")) and len(samples) < last:
            require(boot and FAULT.fullmatch(line), f"bad sensor error on line {number}")
            faults += 1
            previous_streak = 0
    require(len(samples) == last, "conversion log ends before /api")
    latest = (snapshot["uptime_ms"] - snapshot["age_ms"], snapshot["ppm"],
              snapshot["temp_mc"], snapshot["rh_milli"])
    require(samples[last][0] == latest, "final conversion disagrees with /api")
    if snapshot["revision"] == previous_revision:
        require(snapshot["limit"] == (None if previous_limit == -1 else previous_limit),
                "unchanged revision has a different limit in /api")
        expected_streak = 0 if snapshot["sensor_error"] else previous_streak
        require(snapshot["streak"] == expected_streak, "final streak disagrees with /api")

    # The worker can finish before the sampler gets to its printf. Match by
    # identity, never by adjacency. Give the reader a consistent SQLite view.
    admitted = [seq for seq, (_, offer) in samples.items() if offer == "queued"]
    require(list(jobs) == admitted, "missing, extra or out-of-order terminal result")
    counts = Counter(offer for _, offer in samples.values() if offer != "queued")
    sent = sum(effect == "ack" for effect in jobs.values())
    require((sent, len(jobs) - sent, sum(counts.values())) ==
            (snapshot["sent"], snapshot["failed"], snapshot["dropped"]), "archive counters disagree")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        stored = {seq: tuple(values) for seq, *values in db.execute(
            "SELECT sequence, time_ms, ppm, temp_mc, rh_milli FROM readings "
            "WHERE boot=? AND sequence<=?", (boot, last))}
    require(set(stored) <= jobs.keys(), "receiver contains an unoffered reading")
    for seq in jobs:
        require(seq not in stored or stored[seq] == samples[seq][0], f"stored payload differs at {seq}")
        require(jobs[seq] != "ack" or seq in stored, f"acknowledged row {seq} missing")
    gaps = {seq: samples[seq][0][0] - samples[seq - 1][0][0] for seq in range(2, last + 1)}
    longest = max(gaps, key=gaps.get, default=None)
    observed = dict(longest_interval_ms=gaps.get(longest), ending_at=longest,
                    longest_delivery_us=max(upload_us, default=None),
                    minimum_sampler_stack=min(sampler_stack),
                    minimum_uploader_stack=min(uploader_stack, default=None),
                    minimum_internal_heap=min(heap))
    return dict(boot=boot, conversions=last, stored=len(stored), confirmed=sent, observed=observed,
                stored_without_ack=[seq for seq in jobs if seq in stored and jobs[seq] != "ack"],
                unconfirmed_absent=[seq for seq in jobs if seq not in stored],
                dropped=dict(counts), fault_reports_before_last=faults)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("database", type=Path)
    parser.add_argument("--elf", required=True, help="SHA-256 of the selected monitor ELF")
    args = parser.parse_args()
    try:
        print(json.dumps(reconcile(args.log.read_text().splitlines(), json.loads(args.snapshot.read_text()),
                                   args.database, args.elf), indent=2))
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        raise SystemExit(f"Cannot reconcile this run: {exc}")
