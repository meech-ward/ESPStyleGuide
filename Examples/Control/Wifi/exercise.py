"""Trusted bench client. One URI, one final text frame per request and response."""

import argparse
import base64
import hashlib
import http.client
import os
import socket
import sqlite3
import statistics
import struct
import tempfile
import time
from contextlib import closing, ExitStack
from dataclasses import dataclass
from pathlib import Path


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def fields(response, expected):
    name, *parts = response.split()
    require(name == expected, f"expected {expected}, received {response!r}")
    return dict(part.split("=", 1) for part in parts)


def masked(text, opcode=1):
    data = text.encode("ascii")
    require(len(data) <= 125, "only short requests are used in this test")
    mask = os.urandom(4)
    payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
    return bytes([0x80 | opcode, 0x80 | len(data)]) + mask + payload


class Client:
    def __init__(self, host):
        self.host = host

    def __enter__(self):
        self.socket = socket.create_connection((self.host, 80), timeout=4)
        try:
            self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            key = base64.b64encode(os.urandom(16)).decode()
            request = (f"GET /control HTTP/1.1\r\nHost: {self.host}\r\n"
                       "Connection: Upgrade\r\nUpgrade: websocket\r\n"
                       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
            self.socket.sendall(request.encode("ascii"))
            reply = http.client.HTTPResponse(self.socket)
            with reply:
                reply.begin()
                accept = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
                require(reply.status == 101 and
                        reply.getheader("Sec-WebSocket-Accept") == base64.b64encode(accept).decode(),
                        f"failed WebSocket handshake ({reply.status})")
            self.stream = self.socket.makefile("rb")
            return self
        except BaseException:
            self.socket.close()
            raise

    def __exit__(self, *_):
        # Intentionally model a dropped transport without a closing handshake.
        self.stream.close()
        self.socket.close()

    def read(self):
        frame = self.stream.read(2)
        require(len(frame) == 2 and frame[0] == 0x81 and frame[1] <= 126, f"bad response {frame!r}")
        length = frame[1]
        if length == 126:
            length, = struct.unpack(">H", self.stream.read(2))
        require(length <= 320, f"unexpected response length {length}")
        payload = self.stream.read(length)
        require(len(payload) == length, "truncated response")
        return payload.decode("ascii")

    def ask(self, request):
        self.socket.sendall(masked(request))
        return self.read()

    def expect(self, request, expected):
        response = self.ask(request)
        require(response == expected, f"{request!r} returned {response!r}, expected {expected}")

    def status(self, command):
        return fields(self.ask(command), command)


def latest(host):
    with closing(http.client.HTTPConnection(host, timeout=4)) as client:
        client.request("GET", "/latest")
        with client.getresponse() as response:
            require(response.status == 200, f"HTTP {response.status}")
            return response.read().decode("ascii")


def commands(host):
    times = []
    with Client(host) as client:
        before = client.status("STATE")
        require(before["pin"] == "1", before)
        client.expect("SET 0 1", "ORDER")
        for bad in ("SET 1 1x", "SET 1 1\0", "SET 1", "SET -1 5", "SET 4294967296 100"):
            client.expect(bad, "INVALID")
        client.expect("SET 1 101", "RANGE")
        for seq in range(1, 17):
            pct = -50 if seq % 2 else 60
            start = time.monotonic_ns()
            client.expect(f"SET {seq} {pct}", f"APPLIED seq={seq} percent={pct} pin=0")
            times.append((time.monotonic_ns() - start) / 1e6)
        client.expect("SET 16 0", "ORDER")
        client.expect("SET 8 50", "ORDER")
        # Leave HTTPD in recv while the output should expire independently.
        packet = masked("STATE")
        client.socket.sendall(packet[:-2])
        time.sleep(0.40)
        client.socket.sendall(packet[-2:])
        state = fields(client.read(), "STATE")
        require(state["percent"] == "0" and state["pin"] == "1" and
                int(state["expired"]) > int(before["expired"]), state)
        require(250 <= int(state["expiry_ms"]) < 400, state)
        client.expect("SET 17 99", "APPLIED seq=17 percent=99 pin=0")
        client.expect("SET 18 0", "APPLIED seq=18 percent=0 pin=1")
        client.expect("SET 19 99", "APPLIED seq=19 percent=99 pin=0")

    # A second handshake supersedes a still-open connection. A late close
    # from the old session must leave the new controller operational.
    with ExitStack() as lifetime:
        with Client(host) as old:
            quiet = old.status("STATE")
            require(quiet["pin"] == "1" and int(quiet["released"]) > int(before["released"]), quiet)
            survivor = lifetime.enter_context(Client(host))
            old.expect("SET 20 100", "STALE")
            survivor.expect("SET 1 75", "APPLIED seq=1 percent=75 pin=0")
            old.expect("START 1", "STALE")
        survivor.expect("SET 2 10", "APPLIED seq=2 percent=10 pin=0")
        survivor.expect("SET 3 0", "APPLIED seq=3 percent=0 pin=1")
    print(f"COMMANDS accepted={len(times)} median_ms={statistics.median(times):.2f} "
          f"max_ms={max(times):.2f} expiry_ms={state['expiry_ms']}")


def create_samples(db):
    db.execute("""CREATE TABLE IF NOT EXISTS samples (
               boot TEXT, seq INTEGER, ppm INTEGER, temp_mc INTEGER,
               rh_milli INTEGER, time_ms INTEGER, PRIMARY KEY(boot, seq))""")


def prepare(path):
    # A sensor can fail before producing a row. A retry can reuse the same
    # first sequence, so only an individual attempt ID identifies the request.
    with closing(sqlite3.connect(path)) as db, db:
        create_samples(db)
        db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                   id INTEGER PRIMARY KEY, boot TEXT NOT NULL, first_seq INTEGER NOT NULL,
                   requested INTEGER NOT NULL, stored INTEGER NOT NULL DEFAULT 0,
                   offered INTEGER, dropped INTEGER, error INTEGER)""")


def payload(item):
    return tuple(int(item[k]) for k in ("ppm", "temp_mc", "rh_milli", "time_ms"))


def commit(path, boot, item, attempt=None):
    key = (boot, int(item["seq"]))
    values = payload(item)
    with closing(sqlite3.connect(path)) as db, db:
        if attempt is None:
            create_samples(db)
        added = db.execute("INSERT INTO samples VALUES (?,?,?,?,?,?) ON CONFLICT(boot, seq) DO NOTHING",
                           key + values).rowcount
        stored = db.execute("SELECT ppm,temp_mc,rh_milli,time_ms FROM samples WHERE boot=? AND seq=?",
                            key).fetchone()
        if stored != values:
            return "conflict"
        if added and attempt is not None:
            updated = db.execute("""UPDATE attempts SET stored=stored+1 WHERE id=? AND boot=?
                                    AND ? >= first_seq AND ? < first_seq + requested""",
                                 (attempt, boot, key[1], key[1])).rowcount
            require(updated == 1, "Reading outside this attempt")
    return "inserted" if added else "duplicate"


@dataclass(frozen=True)
class Progress:
    first: int
    requested: int
    offered: int
    pending: int
    dropped: int
    running: int
    error: int

    @classmethod
    def parse(cls, status):
        p = cls(**{name: int(value) for name, value in status.items()})
        require(0 <= p.pending and 0 <= p.dropped and
                p.pending + p.dropped <= p.offered <= p.requested <= 10_000 and
                p.running in (0, 1) and not (p.running and p.error) and
                (p.running or p.error or p.offered == p.requested), status)
        if p.requested:
            require(1 <= p.first and p.first + p.requested < 2**32, status)
        else:
            require(not (p.first or p.running or p.error), status)
        return p


def save_outcome(db, attempt, p):
    # The sender may be finished even though we still have rows to ACK.
    if not p.running:
        updated = db.execute("""UPDATE attempts SET offered=?, dropped=?, error=?
                                WHERE id=? AND first_seq=? AND requested=?
                                AND (error IS NULL OR (offered=? AND dropped=? AND error=?))""",
                             (p.offered, p.dropped, p.error, attempt, p.first, p.requested,
                              p.offered, p.dropped, p.error)).rowcount
        require(updated == 1, "Batch identity or terminal status changed")


def last_attempt(db, boot):
    return db.execute("""SELECT id, first_seq, requested, stored, error FROM attempts
                         WHERE boot=? ORDER BY id DESC LIMIT 1""", (boot,)).fetchone()


def start(client, path, boot, previous, count):
    require(not previous.running and not previous.pending, "Batch outstanding. Use --resume first.")
    first = previous.first + previous.offered or 1
    # Reserve an ID before the request. If contact is lost the outcome stays
    # unknown. A later START can overwrite the sender's only PROGRESS record.
    with closing(sqlite3.connect(path)) as db, db:
        last = last_attempt(db, boot)
        if last and last[1:3] == (previous.first, previous.requested) and last[4] is None:
            save_outcome(db, last[0], previous)
        attempt = db.execute("INSERT INTO attempts(boot,first_seq,requested) VALUES(?,?,?)",
                             (boot, first, count)).lastrowid
    client.expect(f"START {count}", "STARTED")
    return attempt, first


def resume(client, path, boot, p, expected_boot):
    require(p.requested, "No current batch")
    acknowledged = p.offered - p.dropped - p.pending
    with closing(sqlite3.connect(path)) as db, db:
        last = last_attempt(db, boot)
        known = last or db.execute("SELECT 1 FROM samples WHERE boot=? LIMIT 1", (boot,)).fetchone()
        require(known or expected_boot == boot, "Unknown boot. Check the board and pass --expected-boot.")

        # The first pending row may already be committed. Counting it as part
        # of the acknowledged prefix could hide a missing, unrecoverable row.
        end = p.first + p.offered
        head = end
        pending_row = None
        if p.pending:
            item = fields(client.ask("READ"), "ITEM")
            head = int(item["seq"])
            require(p.first + acknowledged <= head <= end - p.pending, p)
            pending_row = (head, *payload(item))
        saved = db.execute("""SELECT seq,ppm,temp_mc,rh_milli,time_ms FROM samples
                              WHERE boot=? AND seq>=? AND seq<? ORDER BY seq""",
                           (boot, p.first, end)).fetchall()
        require(sum(row[0] < head for row in saved) == acknowledged,
                "Database is missing acknowledged readings. Supply the original --db.")
        if len(saved) > acknowledged:
            require(len(saved) == acknowledged + 1 and saved[-1] == pending_row,
                    "Database conflicts with the pending reading")

        if last and last[1:3] == (p.first, p.requested):
            attempt = last[0]
            require(last[3] == len(saved) and (last[4] is None or not p.running),
                    "Stored count or batch state changed")
        else:
            # A different client, such as sensor_trial.py, may have started it.
            attempt = db.execute("""INSERT INTO attempts(boot,first_seq,requested,stored)
                                    VALUES(?,?,?,?)""", (boot, p.first, p.requested, len(saved))).lastrowid
        save_outcome(db, attempt, p)
    return attempt


def removed(client, item):
    client.expect(f"ACK {item['seq']}", "REMOVED")


def drain(client, path, boot, count, timeout, *, attempt=None, first=None, pause_ms=0, measure=False):
    # These are host elapsed times. ACK spacing includes waits and empty polls.
    remaining_pause = pause_ms
    max_read = max_commit = max_ack = max_interval = 0
    previous = time.monotonic_ns()
    last_seq = None
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        before = time.monotonic_ns()
        reply = client.ask("READ")
        received = time.monotonic_ns()
        max_read = max(max_read, received - before)
        if reply == "EMPTY":
            p = Progress.parse(client.status("PROGRESS"))
            require(p.requested == count and (first is None or p.first == first), p)
            if not p.running and not p.pending:
                break
            time.sleep(0.08)
            continue
        item = fields(reply, "ITEM")
        seq = int(item["seq"])
        require(first is None or first <= seq < first + count, item)
        require(last_seq is None or last_seq < seq, item)
        require(commit(path, boot, item, attempt) != "conflict", item)
        last_seq = seq
        saved_at = time.monotonic_ns()
        max_commit = max(max_commit, saved_at - received)
        if remaining_pause:
            time.sleep(remaining_pause / 1000)
            remaining_pause = 0
        ack_start = time.monotonic_ns()
        removed(client, item)
        ack_end = time.monotonic_ns()
        max_ack = max(max_ack, ack_end - ack_start)
        max_interval = max(max_interval, ack_end - previous)
        previous = ack_end
    else:
        raise TimeoutError("unfinished acquisition")
    end = p.first + p.offered
    with closing(sqlite3.connect(path)) as db, db:
        saved = db.execute("SELECT seq FROM samples WHERE boot=? AND seq>=? AND seq<? ORDER BY seq",
                           (boot, p.first, end)).fetchall()
        missing = sorted(set(range(p.first, end)) - {seq for seq, in saved})
        require(len(missing) == p.dropped, (p, missing))
        if attempt is not None:
            save_outcome(db, attempt, p)
            require(db.execute("SELECT stored FROM attempts WHERE id=?", (attempt,)).fetchone()
                    == (len(saved),), "Inconsistent commit count")
    print(f"HISTORY first={p.first} count={p.offered} stored={len(saved)} gaps={len(missing)} "
          f"first_gaps={missing[:12]}")
    if p.error:
        raise SystemExit(f"Sensor error {p.error} after {p.offered} of {count} readings. "
                         f"Stored {len(saved)}, dropped {p.dropped}, unproduced {count - p.offered}.")
    if measure:
        print(f"TIMING pause_ms={pause_ms} max_read_ms={max_read/1e6:.2f} "
              f"max_save_ms={max_commit/1e6:.2f} max_ack_ms={max_ack/1e6:.2f} "
              f"max_ack_interval_ms={max_interval/1e6:.2f}")
    return missing


def exercise_history(host, path, boot, capacity):
    with Client(host) as client:
        client.expect("START 0", "REFUSED")
        client.expect("START 18", "STARTED")
        client.expect("START 1", "REFUSED")
        time.sleep(0.24)
        first = fields(client.ask("READ"), "ITEM")
        require(commit(path, boot, first) == "inserted", first)
        # The database committed but the link disappears before ACK.
    time.sleep(1.05 + (capacity - 6) / 10)
    display = fields(latest(host), "SAMPLE")
    require(display["boot"] == boot and int(display["seq"]) > int(first["seq"]) + 5, display)
    with Client(host) as retry:
        require(retry.status("INFO")["boot"] == boot, "board restarted")
        retry.expect(f"ACK {first['seq']}", "MISMATCH")
        replay = fields(retry.ask("READ"), "ITEM")
        require(first == replay and commit(path, boot, replay) == "duplicate", replay)
        require(commit(path, boot, dict(replay, ppm="888")) == "conflict", replay)
        retry.expect(f"ACK {int(first['seq']) + 1}", "MISMATCH")
        removed(retry, replay)
        retry.expect(f"ACK {first['seq']}", "MISMATCH")
        gaps = drain(retry, path, boot, 18, 6)
        require(bool(gaps), "stall did not fill the queue")
        retry.expect("START 6", "STARTED")
        require(not drain(retry, path, boot, 6, 5), "unexpected loss on recovery")
        print("RETRY duplicate=1 conflict=1 stale_ack=rejected latest=independent recovery=ok")


def run(args, path):
    host = args.host
    with Client(host) as client:
        info = client.status("INFO")
        print("BEGIN", info)
        progress = client.status("PROGRESS")
        print(latest(host), progress)
        boot = info["boot"]
        if args.expected_boot:
            require(boot == args.expected_boot, "board restarted")
        if args.start or args.acquire or args.resume:
            if not args.db:
                require(len(boot) == 16 and all(c in "0123456789abcdef" for c in boot), boot)
                path = Path(f"history-{boot}.sqlite")
                print("DATABASE", path)
            prepare(path)
            p = Progress.parse(progress)
            if args.resume:
                attempt = resume(client, path, boot, p, args.expected_boot)
                drain(client, path, boot, p.requested, p.requested * 16 + 6,
                      attempt=attempt, first=p.first)
            else:
                count = args.start or args.acquire
                attempt, first = start(client, path, boot, p, count)
                if args.start:
                    progress = client.status("PROGRESS")
                    print("ACQUIRING", progress)
                    with closing(sqlite3.connect(path)) as db, db:
                        save_outcome(db, attempt, Progress.parse(progress))
                    return
                gaps = drain(client, path, boot, count, count * 16 + 6,
                             attempt=attempt, first=first, pause_ms=args.pause_ms, measure=True)
                if args.expect_gaps:
                    require(bool(gaps), "expected a full queue and accounted loss")
                else:
                    require(not gaps, "unexpected loss")
            print(latest(host))
            return
        if args.probe:
            return
        if args.expect_missing:
            require(info["source"] == "scd4x", info)
            client.expect("START 1", "STARTED")
            time.sleep(1)
            p = client.status("PROGRESS")
            print("MISSING", p, latest(host))
            require(p["running"] == p["offered"] == p["pending"] == "0" and p["error"] != "0", p)
            return
    require(info["source"] == "generated", "Use --acquire N for the sensor build")
    for trial in range(args.repeat):
        commands(host)
        exercise_history(host, path, info["boot"], int(info.get("capacity", 6)))
        with Client(host) as client:
            after = client.status("INFO")
            require(after["boot"] == info["boot"], "rebooted")
            print(f"END run={trial + 1}", after)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--repeat", type=int, default=1)
    mode.add_argument("--acquire", type=int)
    mode.add_argument("--start", type=int, help="request a batch and leave the receiver offline")
    mode.add_argument("--resume", action="store_true", help="reconnect and reconcile the current batch")
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--expect-missing", action="store_true")
    parser.add_argument("--pause-ms", type=int, default=0,
                        help="during --acquire, pause once after saving the first row, before ACK")
    parser.add_argument("--expect-gaps", action="store_true",
                        help="require accounted loss during a deliberate --pause-ms experiment")
    parser.add_argument("--expected-boot", help="reject a different boot before modifying history")
    parser.add_argument("--db", type=Path, help="single-board SQLite file (history-<boot>.sqlite for batch operations)")
    args = parser.parse_args()
    if not 0 <= args.pause_ms <= 5000 or (args.pause_ms and not args.acquire):
        parser.error("--pause-ms requires --acquire and a delay between 0 and 5000 ms")
    if args.expect_gaps and not args.pause_ms:
        parser.error("--expect-gaps requires a deliberate pause")
    if args.repeat <= 0 or any(n is not None and not 1 <= n <= 10000
                               for n in (args.start, args.acquire)):
        parser.error("use positive counts and at most 10000 readings per run")
    with tempfile.TemporaryDirectory() as workspace:
        run(args, args.db or Path(workspace) / "trial.sqlite")
    print("PASS")
