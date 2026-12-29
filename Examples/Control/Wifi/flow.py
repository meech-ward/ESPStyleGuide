"""Lose the active WebSocket after SQLite commit. Keep the sender powered.

At DROP NOW send DROP over USB. Save that console separately as evidence of
the Wi-Fi interruption. HTTP readers can continue polling /latest throughout.
"""
import argparse
from contextlib import ExitStack, closing, nullcontext
import hashlib
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from exercise import Client, commit, latest, removed, require
from sensor_trial import parse, reading


def detect_loss(client):
    # The old TCP socket may survive the radio outage. The sender fences
    # commands from the old Wi-Fi generation by replying STALE in that case.
    start = monotonic()
    sleep(1.5)
    client.socket.settimeout(1.5)
    while monotonic() - start < 8:
        try:
            answer = client.ask("PROGRESS")
        except TimeoutError:
            reason = "timeout"
        except OSError:
            reason = "socket"
        except RuntimeError as error:
            # exercise.Client.read reports a short frame header on EOF.
            if str(error) != "bad response b''":
                raise
            reason = "eof"
        else:
            if answer != "STALE":
                require(answer.startswith("PROGRESS "), "Unexpected probe response")
                sleep(0.2)
                continue
            reason = "stale"
        return f"PROBE result={reason} elapsed_ms={int((monotonic() - start) * 1000)}"
    raise TimeoutError("Old WebSocket still usable. Check the USB disconnect log")


def trial(host, path, count, expected_boot, rows=None):
    """Replay makes the same decisions and commits into a fresh SQLite file."""
    require(2 <= count <= 6, "Choose 2–6 readings to stay within the FIFO")
    live = rows is None

    def observe(fetch):
        if live:
            line = fetch()
            print(line, flush=True)
            return line
        line = next(rows, None)
        require(line, "Truncated capture")
        return line

    def check(line):
        require(observe(lambda: line) == line, f"Expected {line}")

    def progress():
        data = parse(observe(lambda: client.ask("PROGRESS")), "PROGRESS",
                     "first requested offered pending dropped running error")
        return tuple(map(int, data.values()))

    def info():
        data = parse(observe(lambda: client.ask("INFO")), "INFO",
                     "boot source generation heap min_heap largest http_stack sample_stack monitor_stack fifo_bytes capacity")
        require(re.fullmatch("[0-9a-f]{16}", data["boot"]) and data["source"] == "scd4x" and
                data["capacity"] == "6" and data["fifo_bytes"] == "272", "Wrong source")
        require(0 < int(data["largest"]) <= int(data["heap"]) and int(data["generation"]) > 0, data)
        for key in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
            require(0 < int(data[key]) <= int(data["heap"]), key)
        return data

    def snapshot():
        data = parse(observe(lambda: latest(host)), "SAMPLE", "boot seq ppm temp_mc rh_milli age_ms error")
        require(data["boot"] == boot and data["error"] == "0", "HTTP source changed or failed")
        return reading(data, int(data["seq"]))

    def store(seq, retry=False):
        def poll():
            deadline = monotonic() + 16
            while monotonic() < deadline:
                reply = client.ask("READ")
                if reply != "EMPTY":
                    return reply
                p = client.status("PROGRESS")
                require(p["error"] == "0" and (p["running"] == "1" or p["pending"] != "0"), p)
                sleep(0.25)
            raise TimeoutError("Missing sample")

        item = parse(observe(poll), "ITEM", "seq ppm temp_mc rh_milli time_ms")
        row = reading(item, seq) + (int(item["time_ms"]),)
        if retry:
            require(row == saved[0], "Replayed item differs from the committed row")
        else:
            require(row[-1] > (saved[-1][-1] if saved else 0), "Sensor clock stalled")
            saved.append(row)
        result = commit(path, boot, item)
        require(result == ("duplicate" if retry else "inserted"), "Unexpected SQLite result")
        check(f"COMMIT seq={seq} result={result}")
        return item

    saved = []
    check(f"FLOW count={count}")
    with Client(host) if live else nullcontext() as client:
        initial = info()
        boot = initial["boot"]
        require(expected_boot is None or expected_boot == boot, "Unexpected boot")
        start, requested, offered, pending, lost, running, error = progress()
        require(not (pending or running or error) and requested == offered and lost <= offered and
                bool(start) == bool(requested), "Previous batch incomplete")
        first = start + offered if start else 1
        if start:
            require(snapshot()[0] == first - 1, "Previous snapshot and progress disagree")
        else:
            require(observe(lambda: latest(host)) == "EMPTY error=0", "Expected empty sender")
        if live:
            client.expect(f"START {count}", "STARTED")
        check(f"START first={first} count={count} boot={boot}")
        store(first)
        check("DROP NOW")
        event = re.fullmatch(r"PROBE result=(timeout|socket|eof|stale) elapsed_ms=([1-9]\d*)",
                             observe(lambda: detect_loss(client)))
        require(event and 1500 <= int(event[2]) <= 12_000, "No evidence of lost controller")

    # Retry only the handshake. Never repeat START, and never acknowledge on
    # the replacement connection until it has delivered the same oldest row.
    with ExitStack() as stack:
        for attempt, delay in enumerate((250, 500, 1000, 2000), 1):
            prefix = f"CONNECT attempt={attempt} delay_ms={delay} "
            if live:
                sleep(delay / 1000)
                try:
                    client = stack.enter_context(Client(host))
                except OSError:
                    status = "failed"
                else:
                    status = "ready"
            line = observe(lambda: prefix + status)
            if line == prefix + "ready":
                break
            require(line == prefix + "failed", "Wrong retry order")
        else:
            raise TimeoutError("Reconnect budget exhausted")

        after = info()
        advance = int(after["generation"]) - int(initial["generation"])
        require(after["boot"] == boot and 1 <= advance <= attempt, "Reset or unexpected controller")
        for key in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
            require(int(after[key]) <= int(initial[key]), f"{key} rose after reconnect")
        p = progress()
        offered = p[2]
        require(1 <= offered <= count and p == (first, count, offered, offered, 0, p[5], 0) and
                (p[5] == 1 or (p[5] == 0 and offered == count)), "Backlog changed while disconnected")
        current = snapshot()
        require(first + offered - 1 <= current[0] < first + count, "HTTP snapshot outside batch")
        for seq in range(first, first + count):
            item = store(seq, retry=seq == first)
            if seq == current[0]:
                require(current == saved[-1][:4], "HTTP and queued sample disagree")
            if live:
                removed(client, item)
            check(f"ACK seq={seq} REMOVED")
        if live:
            deadline = monotonic() + 5
            while client.status("PROGRESS")["running"] != "0":
                require(monotonic() < deadline, "Sampler did not stop")
                sleep(0.2)
        require(progress() == (first, count, count, 0, 0, 0, 0), "Incomplete batch")
        require(snapshot() == saved[-1][:4], "HTTP and final sample disagree")

    with closing(sqlite3.connect(path)) as db:
        stored = db.execute("SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples "
                            "WHERE boot=? AND seq>=? AND seq<? ORDER BY seq", (boot, first, first + count)).fetchall()
    require(stored == saved, "SQLite and acknowledged history disagree")
    digest = hashlib.sha256(repr(stored).encode("ascii")).hexdigest()
    check(f"SQLITE boot={boot} first={first} stored={count} missing=[] sha256={digest}")
    check("PASS")
    if not live:
        require(next(rows, None) is None, "Extra rows after PASS")


def replay(text, expected_boot=None):
    lines = text.splitlines()
    if lines and re.fullmatch(r"FLASH verified elf=[0-9a-f]{64}", lines[0]):
        lines = lines[1:]
    header = re.fullmatch(r"FLOW count=([2-6])", lines[0] if lines else "")
    require(header, "Invalid flow header")
    with TemporaryDirectory() as directory:
        trial(None, Path(directory) / "replay.sqlite", int(header[1]), expected_boot, iter(lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--count", type=int, choices=range(2, 7))
    parser.add_argument("--expected-boot")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        if args.host or args.db or args.count:
            parser.error("Use --replay FILE alone or with --expected-boot")
        replay(args.replay.read_text(), args.expected_boot)
        print("Flow replay passed. Check sender USB logs separately for the Wi-Fi drop.")
    elif args.host and args.db and args.expected_boot:
        trial(args.host, args.db, args.count or 6, args.expected_boot)
    else:
        parser.error("Use HOST --db PATH --expected-boot TOKEN or --replay FILE")
