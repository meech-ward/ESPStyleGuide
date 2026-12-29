"""Recheck the archived USB views, conversions and receiver rows without any devices."""
import argparse
from collections import defaultdict
from contextlib import closing
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from ble import bracketed, check_reconnect, compare_edits
from export import COLUMNS, ROOT
from report import PANEL, SAMPLE, central, report, require
from timing import compare
from views import compare_views
from outage import check_outage
from workers import worker_summary
from Archive.reconcile import FINISH, reconcile
from Archive.serve import SCHEMA

# Capture order matters. The panel continued to poll across the monitor reboot.
RUNS = ("warm", "steady", "pressure", "restore", "rotation", "clean", "mixed")
MONITOR_ELF = "24cea9eab4e546abaa7b674197331ad31ac569d17427803ee565706f4afa616e"


ALWAYS_ELF = "3635162a1d8ecf1b755dc95eb50b58bd3e1059570616d67aa090e874f8e5fdd2"
EMPTY_ELF = "95f8f36b2141398864838f700ffdfe175af08577f86f5f2b4da3d4b985ec5506"
PAIRED = {
    "backlog": MONITOR_ELF,
    "reload": "a5502cc0f452fb68104cd8abf415ab1aebba1ca464416c34427d8c892d29fee9",
    "outage": "58cffe3c15e39fe4f79dabb9a9e0d7162f36584b74381c136a132e4ace3f2687",
    "always-slow": ALWAYS_ELF, "always-busy": ALWAYS_ELF,
    "empty-busy": EMPTY_ELF, "empty-slow": EMPTY_ELF,
}


def archive(folder, monitor, state, elf):
    # Rehydrate only the receiver's rows. Never populate this table from the sender.
    with TemporaryDirectory() as scratch:
        database = Path(scratch) / "readings.db"
        with (folder / "readings.csv").open(newline="") as stream, closing(sqlite3.connect(database)) as db:
            rows = csv.reader(stream)
            require(next(rows, None) == COLUMNS.split(","), "wrong receiver columns")
            db.execute(SCHEMA)
            previous = 0
            for boot, *fields in rows:
                values = tuple(map(int, fields))
                require(boot == state["boot"] and previous < values[0] <= state["sequence"],
                        "receiver row outside this boot or snapshot")
                db.execute(f"INSERT INTO readings ({COLUMNS}) VALUES (?,?,?,?,?,?)", (boot, *values))
                previous = values[0]
            db.commit()
        return reconcile(monitor, state, database, elf)


def timeline(lines):
    times, offers, failures = [], defaultdict(list), defaultdict(list)
    queued, finished, resumed, wifi = [], [], [], []
    recovering = False
    for line in lines:
        if row := SAMPLE.fullmatch(line):
            seq = int(row[1])
            times.append(int(row[2]))
            if row[9] == "queued":
                queued.append(seq)
            else:
                offers[row[9]].append(seq)
        elif row := FINISH.fullmatch(line):
            seq = int(row[1])
            finished.append(seq)
            if row[2] != "ack":
                failures[row[2]].append(seq)
                recovering = True
            elif recovering:
                resumed.append(seq)
                recovering = False
        elif line.startswith("WIFI "):
            wifi.append([len(times), line])
    # The USB log can stop after enqueue and before the corresponding worker line.
    require(finished == queued[:len(finished)], "out-of-order or unoffered worker result")
    return dict(longest_interval_ms=max((b - a for a, b in zip(times, times[1:])), default=None),
                wifi_after_sample=wifi, dropped_ids=offers, failed_ids=failures,
                next_ack_after_failure=resumed, queued_without_result=queued[len(finished):])


def evidence(name, runs, elf):
    folder = ROOT / name
    state = json.loads((folder / "api.json").read_text())
    monitor = (folder / "monitor.txt").read_text().splitlines()
    # Align by reading identity even when the panel file spans more than one boot.
    views = []
    for source in runs:
        for line in (ROOT / source / "panel.txt").read_text().splitlines():
            if line.startswith("DISPLAY ready "):
                views.append(line)  # Source selection resets the panel's poll counter.
            elif line.startswith("DISPLAY state="):
                row = PANEL.fullmatch(line)
                require(row, f"malformed view in {source}")
                if row[5] == state["boot"]:
                    views.append(line)
    usb = report(monitor, views)
    recovered = sum(a.startswith("DISPLAY state=OFFLINE ") and b.startswith("DISPLAY state=LIVE ")
                    for a, b in zip(views, views[1:]))
    usb["panel"]["offline_to_live"] = recovered
    usb.update(timeline(monitor))
    if name == "pressure":
        usb["poll_timing"] = compare((folder / "panel.txt").read_text().splitlines())
    prefix = archive(folder, monitor, state, elf)
    prefix["retries"] = state["retries"]
    # Pin the captures as well as the conclusions. A redraw or an end-of-log
    # reading outside the SQLite window need not change the headline numbers.
    digest = sha256()
    paths = ["api.json", "readings.csv", "monitor.txt", "panel.txt"]
    if (folder / "views.jsonl").is_file():
        paths.append("views.jsonl")
        browser = (folder / "views.jsonl").read_text().splitlines()
        usb["browsers"] = compare_views(monitor, state["boot"], browser)
    if name in ("outage", "mixed") or (folder / "console.txt").is_file():
        paths.append("console.txt")
        console = (folder / "console.txt").read_text().splitlines()
        usb["s3"] = central(console, state["boot"])
        if name == "mixed":
            compare_edits(monitor, console)
            check_reconnect(console)
            usb["s3"]["checked_windows"] = bracketed(monitor, console)
        if name == "outage":
            usb["outage"] = check_outage(monitor, console, views)
    if name in PAIRED:
        paths.append("server.txt")
        server = (folder / "server.txt").read_text().splitlines()
        prefix["worker"] = worker_summary(name, monitor, server, prefix)
    for path in paths:
        digest.update((folder / path).read_bytes())
    return dict(capture_sha256=digest.hexdigest(), through_snapshot=prefix, full_usb=usb)


def replay(name):
    if name in PAIRED:
        return evidence(name, (name,), PAIRED[name])
    runs = RUNS if name in RUNS else (*RUNS, name)
    return evidence(name, runs, MONITOR_ELF)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", help="print one run's observations, including a new final capture")
    args = parser.parse_args()
    if args.show:
        print(json.dumps(replay(args.show), indent=2))
        return
    for name in (*RUNS, *PAIRED):
        actual = replay(name)
        expected = json.loads((ROOT / name / "expected.json").read_text())
        require(actual == expected, f"{name} changed, compare --show {name} with {name}/expected.json")
        prefix, usb = actual["through_snapshot"], actual["full_usb"]
        print(f"{name} verified {prefix['stored']} stored through {prefix['conversions']}, "
              f"{usb['last_seq']} USB readings, {usb['panel']['distinct_live']} distinct live matches")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        raise SystemExit(f"Cannot replay this trial: {exc}")
