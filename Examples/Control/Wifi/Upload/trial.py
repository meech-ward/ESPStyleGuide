"""Pi observer for a fresh Upload image and one five-reading HTTPS fixture."""
import argparse
from contextlib import closing
from ipaddress import IPv4Address
from pathlib import Path
import sqlite3
import sys
from time import monotonic, sleep

if not Path(__file__).with_name("exercise.py").is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from exercise import (Client, Progress, commit, fields, latest, prepare, removed,
                      require, save_outcome, start)


def wait_for(path, expected, seconds):
    until = monotonic() + seconds
    while monotonic() < until:
        if expected in path.read_text().splitlines():
            return
        sleep(.025)
    raise TimeoutError(expected)


def during_delay(client, peer, item):
    # The HTTPS service logs each effect under its lock before delaying the ACK.
    prefix = f"PUT seq=3 ppm={item['ppm']} "
    pending = prefix + "effect=new status=200 bytes=6 delay_s=6"
    wait_for(peer, pending, 3)
    require(peer.read_text().splitlines()[-1] == pending, "already retried")
    print("WAIT", pending)
    begin = monotonic()
    client.expect("SET 1 40", "APPLIED seq=1 percent=40 pin=0")
    print("APPLIED seq=1 percent=40 pin=0")
    sleep(.38)
    line = client.ask("STATE")
    state = fields(line, "STATE")
    require(state["percent"] == "0" and state["pin"] == "1" and
            state["expired"] == "1" and 250 <= int(state["expiry_ms"]) < 400, state)
    print(line)
    print(client.ask("INFO"))
    print(client.ask("UPLOAD"))
    require(peer.read_text().splitlines()[-1] == pending, "retry preceded the checks")
    print(f"BEFORE_REPEAT elapsed_ms={int((monotonic() - begin) * 1000)}")
    wait_for(peer, prefix + "effect=repeat status=200 bytes=6 delay_s=0", 8)
    print("REPEAT seq=3")


def source(command):
    print("USB C6", command, flush=True)
    require(input() == "OK", f"no confirmation for {command}")


def run(host, path, peer, cancel, stall):
    require(not path.exists(), "Supply a fresh database")
    require(peer.read_text().splitlines() == ["READY port=8443"], "Start a fresh HTTPS server")
    source("SOURCE")
    with Client(host) as client:
        info = client.ask("INFO")
        print(info)
        boot = fields(info, "INFO")["boot"]
        require(fields(info, "INFO")["source"] == "scd4x", info)
        before = Progress.parse(client.status("PROGRESS"))
        require(not before.requested, "Reset and provision the sender")
        empty = "UPLOAD accepted=0 full=0 skipped=0 sent=0 failed=0 stale=0 retries=0"
        client.expect("UPLOAD", empty)
        print(empty)
        prepare(path)
        attempt, first = start(client, path, boot, before, 5)
        require(first == 1, first)
        print("STARTED count=5")
        for seq in range(1, 6):
            deadline = monotonic() + 14
            while monotonic() < deadline:
                row = client.ask("READ")
                if row != "EMPTY":
                    break
                sleep(.16)
            else:
                raise TimeoutError(f"missing sequence {seq}")
            print(row)
            item = fields(row, "ITEM")
            require(int(item["seq"]) == seq and commit(path, boot, item, attempt) == "inserted", item)
            removed(client, item)
            print(f"COMMITTED seq={seq} ack=REMOVED")
            display = latest(host)
            print(display)
            current = fields(display, "SAMPLE")
            require(current["boot"] == boot and current["error"] == "0" and
                    all(current[k] == item[k] for k in ("seq", "ppm", "temp_mc", "rh_milli")), display)
            if stall:
                status = client.ask("UPLOAD")
                print(status)
                if seq == 4:
                    require(status == "UPLOAD accepted=3 full=1 skipped=0 sent=0 failed=0 stale=0 retries=0",
                            status)
                    require(peer.read_text().splitlines() == ["READY port=8443"], "worker already ran")
                    print("PENDING in_flight=1 waiting=2 full=1")
            elif cancel and seq == 2:
                pending = f"PUT seq=2 ppm={item['ppm']} effect=new status=200 bytes=6 delay_s=6"
                wait_for(peer, pending, 3)
                print("WAIT", pending)
                source("PAUSE")
                print(client.ask("UPLOAD"))
            elif seq == 3:
                if cancel:
                    status = client.ask("UPLOAD")
                    print(status)
                    require(status == "UPLOAD accepted=2 full=0 skipped=1 sent=1 failed=0 stale=1 retries=0",
                            status)
                    source("SOURCE")  # Same IP, new selection. Leave 2 and 3 behind.
                else:
                    during_delay(client, peer, item)
        summary = ("PASS requests=4 stored=4 duplicate=0 refused=0" if cancel or stall else
                   "PASS requests=7 stored=5 duplicate=1 refused=0")
        wait_for(peer, summary, 8)
        deadline = monotonic() + 5
        while monotonic() < deadline:
            result = client.ask("UPLOAD")
            progress = client.ask("PROGRESS")
            p = Progress.parse(fields(progress, "PROGRESS"))
            if not p.running and fields(result, "UPLOAD")["sent"] == ("3" if cancel else "4"):
                break
            sleep(.1)
        print(progress)
        print(result)
        require(p == Progress(1, 5, 5, 0, 0, 0, 0), p)
        expected = ("UPLOAD accepted=4 full=0 skipped=1 sent=3 failed=0 stale=1 retries=0" if cancel else
                    "UPLOAD accepted=5 full=0 skipped=0 sent=4 failed=1 stale=0 retries=2")
        if stall:
            expected = "UPLOAD accepted=4 full=1 skipped=0 sent=4 failed=0 stale=0 retries=0"
        require(result == expected, result)
        with closing(sqlite3.connect(path)) as db, db:
            save_outcome(db, attempt, p)
            require(db.execute("SELECT requested,stored,offered,dropped,error FROM attempts").fetchall()
                    == [(5, 5, 5, 0, 0)], "bad history")
        final = client.ask("INFO")
        print(final)
        require(fields(final, "INFO")["boot"] == boot, "reset")
        source("PAUSE")
        print("PASS committed=5 confirmed=4 unconfirmed=0 full=1" if stall else
              "PASS committed=5 confirmed=3 unconfirmed=1 skipped=1" if cancel else
              "PASS committed=5 confirmed=4 unconfirmed=1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=IPv4Address)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--peer", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stall", action="store_true", help="use stall_peer.py and the diagnostic delay")
    mode.add_argument("--cancel", action="store_true", help="use cancel_peer.py and change SOURCE twice")
    args = parser.parse_args()
    run(str(args.host), args.db, args.peer, args.cancel, args.stall)
