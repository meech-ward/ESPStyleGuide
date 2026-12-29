"""Check a six-reading SCD4x batch across a USB-triggered Wi-Fi disconnect.

Send DROP on the sender's USB console when DROP NOW appears. Capture the
disconnect and rejoin on USB separately. INFO counts WebSocket connections.
"""
import argparse
from contextlib import closing, nullcontext
import hashlib
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from exercise import Client, commit, latest, removed, require
from sensor_trial import parse, reading


def trial(host, path, expected_boot, rows=None):
    def observe(fetch):
        if rows is None:
            line = fetch()
            print(line, flush=True)
        else:
            line = next(rows, None)
            require(line, "Truncated trial")
        return line

    def check(line):
        require(observe(lambda: line) == line, f"Expected {line}")

    def connect():
        return Client(host) if host else nullcontext()

    def info():
        data = parse(observe(lambda: client.ask("INFO")), "INFO",
                     "boot source generation heap min_heap largest http_stack sample_stack monitor_stack fifo_bytes capacity")
        require(re.fullmatch("[0-9a-f]{16}", data["boot"]) and data["source"] == "scd4x" and
                data["capacity"] == "6" and data["fifo_bytes"] == "272", "Wrong firmware")
        require(int(data["generation"]) > 0 and 0 < int(data["largest"]) <= int(data["heap"]), data)
        for key in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
            require(0 < int(data[key]) <= int(data["heap"]), key)
        return data

    def progress():
        p = parse(observe(lambda: client.ask("PROGRESS")), "PROGRESS",
                  "first requested offered pending dropped running error")
        return tuple(map(int, p.values()))

    def snapshot():
        data = parse(observe(lambda: latest(host)), "SAMPLE", "boot seq ppm temp_mc rh_milli age_ms error")
        require(data["boot"] == boot and data["error"] == "0" and int(data["age_ms"]) < 12000, data)
        return data

    def read(seq):
        def poll():
            until = monotonic() + 16
            while monotonic() < until:
                result = client.ask("READ")
                if result != "EMPTY":
                    return result
                p = client.status("PROGRESS")
                require(p["error"] == "0" and (p["running"] == "1" or p["pending"] != "0"), p)
                sleep(0.25)
            raise TimeoutError("No fresh conversion")

        item = parse(observe(poll), "ITEM", "seq ppm temp_mc rh_milli time_ms")
        return item, reading(item, seq) + (int(item["time_ms"]),)

    with connect() as client:
        initial = info()
        boot = initial["boot"]
        require(expected_boot is None or boot == expected_boot, "Unexpected boot")
        start, count, offered, pending, dropped, running, error = progress()
        require(not (pending or running or error) and count == offered and dropped <= count and
                bool(start) == bool(count), "Previous batch incomplete")
        first = start + count if start else 1
        if host:
            client.expect("START 6", "STARTED")
        check(f"START first={first} count=6 boot={boot}")
        _, original = read(first)
        require(reading(snapshot(), first) == original[:4], "Wrong initial snapshot")
        require(progress() == (first, 6, 1, 1, 0, 1, 0), "Expected one unacknowledged reading")

    check("DROP NOW")
    if host:
        sleep(12)

    saved = []
    with connect() as client:
        after = info()
        require(after["boot"] == boot and int(after["generation"]) == int(initial["generation"]) + 1,
                "Reset or unexpected controller")
        for key in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
            require(int(after[key]) <= int(initial[key]), f"{key} rose after reconnect")
        p = progress()
        n = p[2]
        require(2 <= n <= 6 and p == (first, 6, n, n, 0, 1, 0), p)
        current = snapshot()
        position = int(current["seq"]) - first
        require(n - 1 <= position < 6, "Latest reading did not advance")
        for seq in range(first, first + 6):
            item, row = read(seq)
            require(seq != first or row == original, "First reading changed")
            require(row[-1] > (saved[-1][-1] if saved else 0), "Sensor clock did not advance")
            if seq == first + position:
                require(reading(current, seq) == row[:4], "Snapshot differs from queued reading")
            require(commit(path, boot, item) == "inserted", "Unexpected SQLite result")
            saved.append(row)
            check(f"COMMIT seq={seq} result=inserted")
            if host:
                removed(client, item)
            check(f"ACK seq={seq} REMOVED")
        if host:
            until = monotonic() + 5
            while client.status("PROGRESS")["running"] != "0":
                require(monotonic() < until, "Sampler did not stop")
                sleep(0.2)
        require(progress() == (first, 6, 6, 0, 0, 0, 0), "Incomplete batch")
        require(reading(snapshot(), first + 5) == saved[-1][:4], "Wrong final snapshot")

    with closing(sqlite3.connect(path)) as db:
        stored = db.execute("SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples "
                            "WHERE boot=? AND seq BETWEEN ? AND ? ORDER BY seq", (boot, first, first + 5)).fetchall()
    require(stored == saved, "SQLite differs from acknowledged rows")
    digest = hashlib.sha256(repr(stored).encode("ascii")).hexdigest()
    check(f"SQLITE boot={boot} first={first} stored=6 missing=[] sha256={digest}")
    check("PASS")
    if rows is not None:
        require(next(rows, None) is None, "Extra rows after PASS")


def replay(text, expected_boot=None):
    lines = text.splitlines()
    if lines and re.fullmatch(r"FLASH verified elf=[0-9a-f]{64}", lines[0]):
        lines = lines[1:]
    with TemporaryDirectory() as directory:
        trial(None, Path(directory) / "replay.sqlite", expected_boot, iter(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--expected-boot")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        if args.host or args.db:
            parser.error("Use --replay FILE alone or with --expected-boot")
        replay(args.replay.read_text(), args.expected_boot)
        print("Six-reading receiver replay passed. Check Wi-Fi events on USB separately.")
    elif args.host and args.db and args.expected_boot:
        trial(args.host, args.db, args.expected_boot)
    else:
        parser.error("Use HOST --db PATH --expected-boot TOKEN or --replay FILE")
