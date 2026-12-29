"""SQLite history for the isolated room monitor bench. No client authentication."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
from pathlib import Path
import re
import sqlite3
import ssl
from time import sleep


SCHEMA = """CREATE TABLE IF NOT EXISTS readings (
    boot TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    time_ms INTEGER NOT NULL,
    ppm INTEGER NOT NULL,
    temp_mc INTEGER NOT NULL,
    rh_milli INTEGER NOT NULL,
    stored_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (boot, sequence)
)"""


def decode(path, payload):
    match = re.fullmatch(r"/samples/([0-9a-f]{16})/([1-9][0-9]{0,9})", path)
    if not match:
        raise ValueError("invalid route")
    boot, sequence = match.group(1), int(match.group(2))
    if not int(boot, 16) or sequence > 0xffffffff:
        raise ValueError("invalid identity")

    time_ms, ppm, temp_mc, rh_milli = map(int, payload.split())
    if (payload != f"{time_ms} {ppm} {temp_mc} {rh_milli}\n".encode("ascii")
            or not 0 <= time_ms < 2**63 or not 0 <= ppm <= 65535
            or not -45000 <= temp_mc <= 130000 or not 0 <= rh_milli <= 100000):
        raise ValueError("invalid measurement")
    return boot, sequence, time_ms, ppm, temp_mc, rh_milli


def configure(connection):
    # This is a per-connection setting. In DELETE mode it also syncs the
    # journal directory after unlink, before we can return a receipt.
    connection.execute("PRAGMA synchronous=EXTRA")
    if connection.execute("PRAGMA synchronous").fetchone() != (3,):
        raise sqlite3.OperationalError("SQLite synchronous=EXTRA unavailable")


def commit(db, sample):
    """A repeated request must match all the originally stored fields."""
    with closing(sqlite3.connect(db, timeout=1)) as connection, connection:
        configure(connection)
        row = connection.execute("""
            INSERT INTO readings(boot,sequence,time_ms,ppm,temp_mc,rh_milli)
            VALUES (?,?,?,?,?,?) ON CONFLICT(boot,sequence) DO NOTHING
            """, sample)
        if row.rowcount:
            return "stored"
        existing = connection.execute("""
            SELECT time_ms,ppm,temp_mc,rh_milli FROM readings
            WHERE boot=? AND sequence=?
            """, sample[:2]).fetchone()
        return "repeat" if existing == sample[2:] else "conflict"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep the bench addresses out of the log.

    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "text/plain")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        try:
            length = self.headers.get_all("Content-Length", [])
            if ("Transfer-Encoding" in self.headers or len(length) != 1
                    or not re.fullmatch(r"[1-9][0-9]?", length[0]) or int(length[0]) > 64):
                raise ValueError("invalid length")
            payload = self.rfile.read(int(length[0]))
            if len(payload) != int(length[0]):
                raise ValueError("incomplete measurement")
            sample = decode(self.path, payload)
        except ValueError:
            return self.reply(400)

        if self.server.refuse_first:
            self.server.refuse_first = False
            print("ARCHIVE injected_http=500", flush=True)
            return self.reply(500)

        boot, sequence = sample[:2]
        refused = self.server.refused
        if refused is not None and sequence <= 12:
            # Two attempts together take longer than one sensor period on
            # this bench. Each pause fits inside the client's I/O timeout.
            sleep(2.2)
            if (boot, sequence) not in refused:
                refused.add((boot, sequence))
                print(f"ARCHIVE boot={boot} seq={sequence} effect=busy", flush=True)
                return self.reply(503)

        try:
            effect = commit(self.server.database, sample)
        except sqlite3.Error:
            return self.reply(503)

        print(f"ARCHIVE boot={boot} seq={sequence} effect={effect}", flush=True)
        if effect == "conflict":
            return self.reply(409)
        if self.server.lose_first_ack and effect == "stored":
            self.server.lose_first_ack = False
            print("ARCHIVE no_reply_after_commit", flush=True)
            return
        if self.server.pause_at == sequence and effect == "stored":
            self.server.pause_at = None
            sleep(4)
        if self.server.slow_start and sequence <= 12:
            # Delay both the first receipt and any identical retry. Commit
            # has already released SQLite. The single worker also delays
            # acceptance of the next connection.
            sleep(4)
        self.reply(200, f"ACK {boot} {sequence}\n".encode("ascii"))


class Server(HTTPServer):
    """A single C6 worker owns one request at a time on this bench."""
    def __init__(self, address, identity, database, *, lose_first_ack=False, slow_start=False,
                 busy_start=False, pause_at=None, refuse_first=False):
        if pause_at is not None and not 1 <= pause_at < 2**32:
            raise ValueError("expected a positive uint32 sequence")
        if sum((lose_first_ack, slow_start, busy_start, pause_at is not None, refuse_first)) > 1:
            raise ValueError("choose at most one trial")
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_cert_chain(identity / "server.pem", identity / "server.key")
        self.database = database
        with closing(sqlite3.connect(database)) as connection, connection:
            configure(connection)
            connection.execute(SCHEMA)
        self.lose_first_ack = lose_first_ack
        self.refuse_first = refuse_first
        self.pause_at = pause_at
        self.slow_start = slow_start
        self.refused = set() if busy_start else None
        super().__init__(address, Handler)

    def get_request(self):
        raw, address = super().get_request()
        raw.settimeout(5)
        try:
            return self.context.wrap_socket(raw, server_side=True), address
        except OSError:
            raw.close()
            raise

    def handle_error(self, request, client_address):
        print("ARCHIVE request interrupted", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--port", type=int, default=8443)
    trial = parser.add_mutually_exclusive_group()
    trial.add_argument("--lose-first-ack", action="store_true")
    trial.add_argument("--refuse-first", action="store_true",
                       help="return HTTP 500 once before committing the first valid PUT")
    trial.add_argument("--slow-start", action="store_true",
                       help="wait four seconds after commit for sequences 1–12, including repeats")
    trial.add_argument("--busy-start", action="store_true",
                       help="pause 2.2 s per request for 1–12, refuse the first with 503 before commit")
    trial.add_argument("--pause-at", type=int, help="pause four seconds after the first commit at this sequence")
    args = parser.parse_args()
    if args.bind.is_unspecified or args.bind.is_multicast or int(args.bind) == 0xffffffff:
        parser.error("bind to the individual IPv4 address of the bench interface")
    with Server((str(args.bind), args.port), args.identity, args.db,
                lose_first_ack=args.lose_first_ack, slow_start=args.slow_start,
                busy_start=args.busy_start, pause_at=args.pause_at, refuse_first=args.refuse_first) as server:
        print(f"READY port={server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
