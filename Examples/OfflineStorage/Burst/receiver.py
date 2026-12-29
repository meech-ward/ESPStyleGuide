"""Measure bounded HTTP/1.1 reuse on the isolated SQLite bench. No client authentication."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import re
import sqlite3
import sys

# On the Pi, serve.py can also sit beside this file.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "RoomMonitor/Archive"))
import serve


class Handler(serve.Handler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.server.sessions += 1
        self.session = self.server.sessions
        self.index = 0

    def do_PUT(self):
        reuse = self.request_version == "HTTP/1.1" and not self.close_connection
        self.close_connection = True  # All error paths, including a lost reply, close the socket.
        lengths = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                or not re.fullmatch(r"[1-9][0-9]?", lengths[0]) or int(lengths[0]) > 64):
            return self.reply(400)
        length = int(lengths[0])
        body = self.rfile.read(length)
        if len(body) != length:
            return self.reply(400)
        try:
            sample = serve.decode(self.path, body)
        except ValueError:
            return self.reply(400)

        boot, seq = sample[:2]
        self.index += 1
        print(f"SESSION id={self.session} index={self.index} boot={boot} seq={seq}", flush=True)
        try:
            effect = serve.commit(self.server.database, sample)
        except sqlite3.Error:
            return self.reply(503)
        print(f"ARCHIVE boot={boot} seq={seq} effect={effect}", flush=True)
        if effect == "conflict":
            return self.reply(409)
        if effect == "stored" and self.server.lose_at == seq:
            self.server.lose_at = None
            print("ARCHIVE no_reply_after_commit", flush=True)
            return

        ack = f"ACK {boot} {seq}\n".encode("ascii")
        group, offset = divmod(seq - 1, 12)
        # Keep group boundaries even after a retry. The independent count caps repeats.
        if not reuse or group % 4 in (0, 3) or offset == 11 or self.index >= 12:
            return self.reply(200, ack)
        self.close_connection = False
        self.send_response(200)
        self.send_header("Content-Length", str(len(ack)))
        self.send_header("Content-Type", "text/plain")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(ack)


class Server(serve.Server):
    def __init__(self, address, identity, database, *, lose_at=None):
        if lose_at is not None and not 1 <= lose_at < 2**32:
            raise ValueError("expected a positive uint32 sequence")
        super().__init__(address, identity, database)
        self.RequestHandlerClass = Handler
        self.sessions = 0
        self.lose_at = lose_at


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--lose-at", type=int, help="drop the reply after first storing this sequence")
    args = parser.parse_args()
    if args.bind.is_unspecified or args.bind.is_multicast or int(args.bind) == 0xffffffff:
        parser.error("bind to the individual IPv4 address of the bench interface")
    if args.lose_at is not None and not 1 <= args.lose_at < 2**32:
        parser.error("expected a positive uint32 sequence")
    with Server((str(args.bind), args.port), args.identity, args.db, lose_at=args.lose_at) as server:
        print(f"READY port={server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
