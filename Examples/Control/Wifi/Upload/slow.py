"""Withhold the first recorder ACK. Observe the other three consumers through overflow."""
import argparse
from contextlib import closing
from ipaddress import IPv4Address
from pathlib import Path
import sqlite3
from time import monotonic, sleep

from trial import source, wait_for
from exercise import (Client, Progress, commit, drain, fields, latest, prepare,
                      require, resume, start)


def run(host, path, peer):
    require(not path.exists(), "Use a fresh database")
    require(peer.read_text().splitlines() == ["READY port=8443"], "Start a fresh history_peer.py")
    source("SOURCE")
    with Client(host) as client:
        info = client.ask("INFO")
        print(info)
        first = fields(info, "INFO")
        boot = first["boot"]
        require(first["source"] == "scd4x" and first["capacity"] == "6", info)
        before = Progress.parse(client.status("PROGRESS"))
        require(not before.requested, "Use a fresh sender boot")
        prepare(path)
        attempt, _ = start(client, path, boot, before, 12)
        print("STARTED count=12")
        for seq in range(1, 9):
            deadline = monotonic() + 14
            while monotonic() < deadline:
                progress = client.ask("PROGRESS")
                p = Progress.parse(fields(progress, "PROGRESS"))
                require(not p.error and p.running, p)
                if p.offered >= seq:
                    break
                sleep(.22)
            require(p == Progress(1, 12, seq, min(6, seq), max(seq - 6, 0), 1, 0), p)
            print(progress)
            snapshot = latest(host)
            seen = fields(snapshot, "SAMPLE")
            require(seen["boot"] == boot and int(seen["seq"]) == seq and seen["error"] == "0", seen)
            print(snapshot)
            if seq == 1:
                row = client.ask("READ")
                item = fields(row, "ITEM")
                require(item["seq"] == "1" and commit(path, boot, item, attempt) == "inserted", row)
                print(row)
                print("COMMITTED seq=1 ack=WITHHELD")
        client.expect("READ", row)
        print("DISCONNECT pending=6 dropped=2 head=1")

    with Client(host) as client:
        info = client.ask("INFO")
        print(info)
        require(fields(info, "INFO")["boot"] == boot, "unexpected reboot")
        current = Progress.parse(client.status("PROGRESS"))
        require(current == p and resume(client, path, boot, current, boot) == attempt, current)
        print("RESUMED first=1 pending=6")
        gaps = drain(client, path, boot, 12, 40, attempt=attempt, first=1)
        require(gaps == [7, 8], gaps)
        wait_for(peer, "PASS requests=12 stored=12 duplicate=0 refused=0", 9)
        deadline = monotonic() + 5
        while monotonic() < deadline:
            result = client.ask("UPLOAD")
            if fields(result, "UPLOAD")["sent"] == "12":
                break
            sleep(.1)
        print(result)
        require(result == "UPLOAD accepted=12 full=0 skipped=0 sent=12 failed=0 stale=0 retries=0", result)
        final = client.ask("PROGRESS")
        print(final)
        require(Progress.parse(fields(final, "PROGRESS")) == Progress(1, 12, 12, 0, 2, 0, 0), final)
        print(client.ask("INFO"))
        print(latest(host))
        with closing(sqlite3.connect(path)) as db:
            require(db.execute("SELECT requested,stored,offered,dropped,error FROM attempts").fetchall()
                    == [(12, 10, 12, 2, 0)], "unexpected history")
        source("PAUSE")
        print("PASS committed=10 confirmed=12 missing=7,8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=IPv4Address)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--peer", type=Path, required=True)
    args = parser.parse_args()
    run(str(args.host), args.db, args.peer)
