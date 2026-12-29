"""Export a stopped bench capture and a standalone receiver database for offline replay."""
import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import sqlite3

from report import BLE, BOOT, FAIL, PANEL, READ, SAMPLE, SET, WEB, require
from views import compare_views
from timing import POLL
from Archive.reconcile import FAULT, FINISH

ROOT = Path(__file__).resolve().parent
COLUMNS = "boot,sequence,time_ms,ppm,temp_mc,rh_milli"
EVENT = re.compile(r"TIME OK|ROOM HTTP status=0 port=80|WIFI (?:source=ok|drop=ESP_OK|disconnected reason=\d+ rssi=-?\d+)")
LINK = re.compile(r"BLE (?:connected|down reason=\d+|reset reason=-?\d+)")
CENTRAL = re.compile(
    r"COMMAND (?:ID|READ|SET \d+|CONNECT|DISCONNECT)|(?:BEFORE|AFTER) seq=\d+|END (?:PASS|FAIL)"
    r"|CONNECTED target=RoomAir|SET needs=READ|DOWN reason=\d+"
    r"|ID profile=sense elf_sha256=[0-9a-f]{64} reset=\d+ target=RoomAir linked=[01] sdk=v[\d.]+")
STARTUP = re.compile(r"DISPLAY ready mode=spi port=80 strip=4800|DISPLAY startup touch=\w+ rtc=\w+ draw_us=\d+")
FIELDS = ("boot revision limit from_default uncertain latest result ppm temp_mc rh_milli sequence age_ms "
          "sensor_error storage_error warning streak uptime_ms queued sent dropped failed retries heap min_heap stack")


OUTCOME = r"(ack|setup|certificate|transport|busy|refused|bad_reply|retired)"
RETRY = re.compile(
    rf"RETRY seq=(\d+) wait_us=(\d+) first_us=(\d+) first={OUTCOME} waiting=(\d+) "
    rf"backoff_us=(\d+) second_us=(\d+) result={OUTCOME}")
OPEN = re.compile(r"ARCHIVE open tls=-?\d+ flags=-?\d+")
SERVER = re.compile(r"ARCHIVE boot=([0-9a-f]{16}) seq=(\d+) effect=(stored|busy|repeat|conflict)")


def export(prefix, paired=False):
    require(re.fullmatch("[a-z][a-z0-9_-]*", prefix.name), "use a simple run name")
    snapshot = json.loads(prefix.with_suffix(".snapshot").read_text())
    state = {key: snapshot[key] for key in FIELDS.split()}
    monitor, panel, server = [], [], []
    for line in prefix.with_suffix(".monitor").read_text().splitlines():
        if line.startswith("WIFI ip="):
            monitor.append("WIFI lease")
        elif any(rule.fullmatch(line) for rule in (BOOT, SAMPLE, FAULT, FINISH, BLE, WEB, EVENT, LINK, RETRY, OPEN)):
            monitor.append(line)
        elif line.startswith(("ROOM ", "ARCHIVE ", "WEB ", "BLE ", "WIFI ", "TIME ", "RETRY ")):
            raise ValueError("inspect unrecognized monitor event before sharing")
    for line in prefix.with_suffix(".panel").read_text().splitlines():
        if paired:
            # A USB reader can start mid-row with old buffered text. Keep
            # complete views of this boot, including the offline redraws.
            marker = "DISPLAY state="
            if marker in line:
                row = marker + line.rsplit(marker, 1)[1]
                match = PANEL.fullmatch(row)
                require(match, "incomplete panel observation")
                if match[5] == state["boot"]:
                    panel.append(row)
        elif line.startswith("DISPLAY "):
            require(PANEL.fullmatch(line) or STARTUP.fullmatch(line), "inspect unrecognized display event")
            panel.append(line)
        elif line.startswith("POLL "):
            require(POLL.fullmatch(line), "inspect unrecognized poll")
            panel.append(line)

    if paired:
        for line in prefix.with_suffix(".server").read_text().splitlines():
            if line in ("READY port=8443", "ARCHIVE request interrupted"):
                continue
            match = SERVER.fullmatch(line)
            require(match, "unexpected receiver row")
            if match[1] == state["boot"] and int(match[2]) <= state["sequence"]:
                server.append(line)
        require(panel and server, "no matching panel or receiver capture")
    database = prefix.with_suffix(".db").resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(database, uri=True)) as db:
        stored = db.execute(f"SELECT {COLUMNS} FROM readings WHERE boot=? AND sequence<=? ORDER BY sequence",
                            (state["boot"], state["sequence"])).fetchall()

    views, console = [], []
    if prefix.with_suffix(".views").exists():
        fields = "width boot revision status reading ppm temperature humidity".split()
        for line in prefix.with_suffix(".views").read_text().splitlines():
            view = json.loads(line)
            require(set(view) == set(fields), "unexpected browser fields")
            views.append(json.dumps(view, separators=(",", ":")))
        compare_views(monitor, state["boot"], views)
    if prefix.with_suffix(".central").exists():
        for line in prefix.with_suffix(".central").read_text().splitlines():
            require(any(rule.fullmatch(line) for rule in (CENTRAL, READ, SET, FAIL)),
                    "inspect unrecognized console event before sharing")
            console.append(line)

    folder = ROOT / prefix.name
    folder.mkdir()
    if server:
        (folder / "server.txt").write_text("\n".join(server) + "\n")
    if views:
        (folder / "views.jsonl").write_text("\n".join(views) + "\n")
    if console:
        (folder / "console.txt").write_text("\n".join(console) + "\n")
    (folder / "monitor.txt").write_text("\n".join(monitor) + "\n")
    (folder / "panel.txt").write_text("\n".join(panel) + "\n")
    (folder / "api.json").write_text(json.dumps(state, indent=2) + "\n")
    with (folder / "readings.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(COLUMNS.split(","))
        writer.writerows(stored)
    print(f"{folder.name} exported {len(stored)} stored rows through sequence {state['sequence']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="path without .monitor, .panel, .snapshot or .db")
    parser.add_argument("--paired", action="store_true", help="include .server and only this boot's panel rows")
    args = parser.parse_args()
    export(args.prefix, args.paired)
