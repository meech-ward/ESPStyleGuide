"""Exercise a real SCD4x sender. Replay one stdout capture against scratch SQLite."""
import argparse
from contextlib import closing, nullcontext
import hashlib
from pathlib import Path
import re
import sqlite3
import tempfile
from time import monotonic, sleep

from exercise import Client, commit, fields, latest, removed, require


def parse(line, name, keys):
    data = fields(line, name)
    require(list(data) == keys.split() and len(line.split()) == len(data) + 1, f"Malformed {name}")
    for key, value in data.items():
        if key not in ("boot", "source"):
            require(str(int(value)) == value and (key == "temp_mc" or int(value) >= 0), key)
    return data


def reading(data, seq):
    require(int(data["seq"]) == seq and 0 < int(data["ppm"]) <= 65535 and
            -45000 <= int(data["temp_mc"]) <= 130000 and 0 <= int(data["rh_milli"]) <= 100000,
            f"Invalid reading for sequence {seq}")
    return tuple(int(data[k]) for k in ("seq", "ppm", "temp_mc", "rh_milli"))


def trial(host, path, count, outage=False, expected_boot=None, rows=None):
    """One transcript, same assertions and database operations live or offline."""
    require(1 <= count <= 60, "Choose 1–60 readings")
    until = monotonic() + count * 16 + 12

    def connection():
        return Client(host) if host else nullcontext()

    def observe(fetch):
        if rows is not None:
            line = next(rows, None)
            require(line, "Truncated trial")
        else:
            line = fetch()
            print(line, flush=True)
        return line

    def check(line):
        require(observe(lambda: line) == line, f"Expected {line}")

    def progress():
        return parse(observe(lambda: client.ask("PROGRESS")), "PROGRESS",
                     "first requested offered pending dropped running error")

    def info(previous=None, advance=0):
        data = parse(observe(lambda: client.ask("INFO")), "INFO",
                     "boot source generation heap min_heap largest http_stack sample_stack monitor_stack fifo_bytes capacity")
        require(re.fullmatch("[0-9a-f]{16}", data["boot"]) and data["source"] == "scd4x" and
                data["capacity"] == "6" and data["fifo_bytes"] == "272", "Expected a six-slot SCD4x sender")
        require(0 < int(data["largest"]) <= int(data["heap"]) and int(data["generation"]) > 0, data)
        for key in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
            require(0 < int(data[key]) <= int(data["heap"]), key)
            if previous:
                require(int(data[key]) <= int(previous[key]), f"{key} rose across sessions")
        if previous:
            require(data["boot"] == previous["boot"] and
                    int(data["generation"]) == int(previous["generation"]) + advance, "Session changed")
        return data

    def wait_item():
        while monotonic() < until:
            reply = client.ask("READ")
            if reply != "EMPTY":
                return reply
            p = client.status("PROGRESS")
            require(p["error"] == "0" and (p["running"] == "1" or p["pending"] != "0"), p)
            sleep(0.25)
        raise TimeoutError("No sample")

    def snapshot(seq):
        def wait_latest():
            while monotonic() < until:
                line = latest(host)
                sample = fields(line, "SAMPLE")
                require(sample["boot"] == boot and sample["error"] == "0", "Sensor or boot changed")
                if int(sample["seq"]) >= seq:
                    return line
                sleep(0.4)
            raise TimeoutError("No latest reading")

        sample = parse(observe(wait_latest), "SAMPLE", "boot seq ppm temp_mc rh_milli age_ms error")
        require(sample["boot"] == boot and sample["error"] == "0", "Sensor or boot changed")
        return reading(sample, seq), int(sample["age_ms"])

    def store(seq, duplicate=False):
        item = parse(observe(wait_item), "ITEM", "seq ppm temp_mc rh_milli time_ms")
        row = reading(item, seq) + (int(item["time_ms"]),)
        if duplicate:
            require(row == saved[0], "Retry changed the committed payload")
        else:
            require(row[-1] > (saved[-1][-1] if saved else 0), "Non-increasing sensor timestamp")
            saved.append(row)
        result = commit(path, boot, item)
        require(result == ("duplicate" if duplicate else "inserted"), f"Unexpected SQLite result {result}")
        check(f"COMMIT seq={seq} result={result}")
        return item

    def finished(pending):
        # The final conversion can arrive before the sampler finishes cleanup.
        if host:
            while client.status("PROGRESS")["running"] != "0":
                require(monotonic() < until, "Batch did not stop")
                sleep(0.2)
        p = progress()
        require(tuple(map(int, p.values())) == (first, count, count, pending, count - keep, 0, 0), p)

    check(f"TRIAL count={count} outage={int(outage)}")
    saved = []
    with connection() as client:
        initial = info()
        boot = initial["boot"]
        require(not expected_boot or expected_boot == boot, "Unexpected initial boot")
        previous = progress()
        start, requested, offered, pending, lost, running, error = map(int, previous.values())
        require(not (pending or running or error) and requested == offered and lost <= offered and
                bool(start) == bool(requested), "Previous batch incomplete or failed")
        first = start + offered if start else 1
        if first > 1:
            snapshot(first - 1)
        else:
            require(observe(lambda: latest(host)) == "EMPTY error=0", "Expected a clean sender")
        capacity = int(initial["capacity"])
        require(not outage or count > capacity, "Outage must exceed FIFO capacity")
        keep = capacity if outage else count
        if host:
            client.expect(f"START {count}", "STARTED")
        check(f"START first={first} count={count} boot={boot}")
        store(first)
        # Drop this connection between the first SQLite commit and its ACK.

    samples = {}
    if outage:
        # Poll HTTP only, leaving the recorder blocked through the final offer.
        for seq in range(first, first + count):
            samples[seq] = snapshot(seq)
    with connection() as client:
        rejoined = info(initial, advance=1)
        if outage:
            finished(keep)
        for seq in range(first, first + keep):
            item = store(seq, duplicate=seq == first)
            if not outage:
                samples[seq] = snapshot(seq)
            require(samples[seq][0] == saved[seq - first][:4], "HTTP and history disagree")
            if host:
                removed(client, item)
            check(f"ACK seq={seq} REMOVED")
        finished(0)
        last = first + count - 1
        final, age = snapshot(last)
        require(final == samples[last][0] and age >= samples[last][1], "Latest sample changed")
        info(rejoined)

    with closing(sqlite3.connect(path)) as db:
        stored = db.execute("SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples "
                            "WHERE boot=? AND seq BETWEEN ? AND ? ORDER BY seq", (boot, first, last)).fetchall()
    require(stored == saved, "SQLite and acknowledged history disagree")
    digest = hashlib.sha256(repr(stored).encode("ascii")).hexdigest()
    gaps = list(range(first + keep, last + 1))
    check(f"SQLITE boot={boot} first={first} stored={len(stored)} missing={gaps} sha256={digest}")
    check("PASS")
    if rows is not None:
        require(next(rows, None) is None, "Extra rows after PASS")


def replay(text, expected_boot=None):
    lines = text.splitlines()
    if lines and re.fullmatch(r"FLASH verified elf=[0-9a-f]{64}", lines[0]):
        lines = lines[1:]
    header = re.fullmatch(r"TRIAL count=(\d+) outage=([01])", lines[0] if lines else "")
    require(header, "Invalid trial header")
    with tempfile.TemporaryDirectory() as directory:
        trial(None, Path(directory) / "replay.sqlite", int(header[1]), header[2] == "1", expected_boot, iter(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--count", type=int)
    parser.add_argument("--outage", action="store_true")
    parser.add_argument("--expected-boot")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        if args.host or args.db or args.count is not None or args.outage:
            parser.error("Use --replay FILE alone or with --expected-boot")
        replay(args.replay.read_text(), args.expected_boot)
        print("Sensor replay passed.")
    elif args.host and args.db:
        count = args.count if args.count is not None else (10 if args.outage else 12)
        trial(args.host, args.db, count, args.outage, args.expected_boot)
    else:
        parser.error("Use HOST --db PATH or --replay FILE")
