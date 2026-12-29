"""Small WebSocket server for an isolated bench. The board dials this host."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import re
import select
import socket
import struct
from time import monotonic, sleep

PORT = 8123
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def packet(opcode, data=b"", *, final=True):
    """One server frame. Use connection.raw() to split it across TCP writes."""
    require(len(data) < 65536, "test frame too large")
    first = opcode | (128 if final else 0)
    if len(data) < 126:
        return bytes([first, len(data)]) + data
    return struct.pack("!BBH", first, 126, len(data)) + data


class Connection:
    def __init__(self, sock):
        self.sock = sock

    def raw(self, data):
        self.sock.settimeout(3)
        self.sock.sendall(data)

    def frame(self, opcode, data=b"", *, final=True):
        self.raw(packet(opcode, data, final=final))

    def send(self, text):
        self.frame(1, text.encode("ascii"))

    def _read(self, size, end):
        data = bytearray()
        while len(data) < size:
            remaining = end - monotonic()
            if remaining <= 0:
                raise TimeoutError("reply deadline")
            self.sock.settimeout(remaining)
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise EOFError("peer closed")
            data.extend(chunk)
        return bytes(data)

    def _receive(self, end):
        first, length = self._read(2, end)
        require(first in (0x81, 0x88, 0x89, 0x8a), f"unexpected frame {first}")
        require(length & 128, "unmasked client frame")
        length &= 127
        if length == 126:
            length, = struct.unpack("!H", self._read(2, end))
        require(length <= (128 if first == 0x81 else 125), f"unexpected length {length}")
        mask = self._read(4, end)
        value = self._read(length, end)
        return first & 15, bytes(b ^ mask[i % 4] for i, b in enumerate(value))

    def receive(self, timeout=5):
        return self._receive(monotonic() + timeout)

    def _next(self, timeout):
        end = monotonic() + timeout
        while True:
            code, data = self._receive(end)
            if code != 9:
                return code, data
            self.frame(10, data)

    def text(self, timeout=5):
        code, value = self._next(timeout)
        require(code == 1, f"expected text, received {code}")
        return value.decode("ascii")

    def expect(self, text, timeout=5):
        actual = self.text(timeout)
        require(actual == text, f"expected {text!r}, received {actual!r}")

    def closed(self, timeout=5):
        self.sock.settimeout(timeout)
        try:
            require(not self.sock.recv(1), "unexpected response before shutdown")
        except ConnectionResetError:
            pass

    def close(self):
        normal = struct.pack("!H", 1000)
        self.frame(8, normal)
        require(self._next(5) == (8, normal), "missing close frame")
        self.closed()


def listen(host):
    server = socket.create_server((host, PORT), backlog=1)
    return server


def upgrade(sock):
    end = monotonic() + 4
    lines = bytearray()
    while not lines.endswith(b"\r\n\r\n"):
        remaining = end - monotonic()
        if remaining <= 0:
            raise TimeoutError("handshake deadline")
        sock.settimeout(remaining)
        data = sock.recv(1024)
        require(data and len(lines) + len(data) <= 4096, "incomplete upgrade")
        lines.extend(data)
    start, *fields = bytes(lines[:-4]).split(b"\r\n")
    require(start == b"GET /bench HTTP/1.1", "wrong path")
    headers = {}
    for field in fields:
        key, value = field.split(b":", 1)
        headers[key.lower()] = value.strip()
    require(headers[b"upgrade"].lower() == b"websocket" and
            headers[b"connection"].lower() == b"upgrade" and
            headers[b"sec-websocket-version"] == b"13", "wrong upgrade headers")
    key = headers[b"sec-websocket-key"]
    require(len(base64.b64decode(key, validate=True)) == 16, "unexpected client key")
    answer = base64.b64encode(hashlib.sha1(key + GUID).digest())
    return (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + answer + b"\r\n\r\n")


@contextmanager
def accept(server, timeout=30, *, greeting=b""):
    server.settimeout(timeout)
    sock, _ = server.accept()
    with sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client = Connection(sock)
        client.raw(upgrade(sock) + greeting)
        yield client


def status(client, previous=0, *, sent=False):
    if not sent:
        client.send("INFO")
    line = client.text()
    match = re.fullmatch(r"INFO session=(\d+) heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)", line)
    require(match is not None, f"invalid status {line!r}")
    session, heap, minimum, largest, stack = map(int, match.groups())
    require(0 < minimum <= heap and 0 < largest <= heap and stack > 0, "resource counters")
    require(session > 0 and (not previous or session == previous + 1), "connection sequence")
    print(line, flush=True)
    return session


def exchange(client, session):
    client.send("SAY x 1 a")
    client.expect("INVALID")
    client.frame(1, f"SAY {session} 1 ".encode(), final=False)
    client.frame(9, b"between")
    require(client.receive() == (10, b"between"), "ping inside fragmented message")
    client.frame(0, b"frag", final=False)
    client.frame(0, b"ments")
    client.expect("OK 1 fragments")
    client.send(f"SAY {session} 1 duplicate")
    client.expect("ORDER")
    prefix = f"SAY {session} 2 "
    body = "x" * (128 - len(prefix))
    wire = packet(1, (prefix + body).encode())
    client.raw(wire[:12])
    sleep(0.12)
    client.raw(wire[12:])
    client.expect(f"OK 2 {body}")
    client.raw(packet(1, f"SAY {session} 3 a".encode()) + packet(1, f"SAY {session} 4 b".encode()))
    client.expect("OK 3 a")
    client.expect("OK 4 b")
    print("EXCHANGE fragments=3 interleaved_ping=ok order=ok split_bytes=128 joined=2", flush=True)


def refuse(server):
    # Exercise the adapter's capped backoff without changing the network.
    last = None
    for i in range(6):
        server.settimeout(12)
        sock, _ = server.accept()
        with sock:
            upgrade(sock)
            now = monotonic()
            if last is not None:
                elapsed = round((now - last) * 1000)
                planned = min(250 << i, 4000)
                require(elapsed >= planned - 100, f"short retry {elapsed} ms")
                print(f"RETRY planned_ms={planned} observed_ms={elapsed}", flush=True)
            last = now
            sock.sendall(b"HTTP/1.1 503 Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")


def wait_for_drop(server, client, timeout=40):
    # Losing Wi-Fi can leave the old socket readable only on the C6 side.
    # Observe the listener too, so a reconnect can finish its HTTP upgrade.
    end = monotonic() + timeout
    while True:
        remaining = end - monotonic()
        if remaining <= 0:
            raise TimeoutError("no interruption or reconnect")
        ready, _, _ = select.select([server, client.sock], [], [], remaining)
        if server in ready:
            return "replacement"
        if client.sock in ready:
            try:
                code, data = client.receive(timeout=min(2, remaining))
                require(code == 9, "unexpected application data during DROP")
                client.frame(10, data)
            except (EOFError, ConnectionResetError, BrokenPipeError):
                return "closed"


def run(server, rounds, drop):
    print(f"READY port={PORT} rounds={rounds} drop={int(drop)}", flush=True)
    with accept(server, timeout=90, greeting=packet(1, b"INFO")) as client:
        session = status(client, sent=True)
        exchange(client, session)
        client.frame(1, f"SAY {session} 5 unfinished".encode(), final=False)
        client.frame(9, b"seen")
        require(client.receive() == (10, b"seen"), "missing fragment barrier")
        # Leave this message unfinished and drop TCP.
    print("ABORT partial=confirmed", flush=True)
    refuse(server)
    with accept(server) as client:
        previous = session
        session = status(client, previous)
        client.send(f"SAY {previous} 5 late")
        client.expect("STALE")
        client.send(f"SAY {session} 1 current")
        client.expect("OK 1 current")
        client.close()
    print("REJOIN old=STALE fresh=ok close=ok", flush=True)
    for reason, data in [
        ("size", packet(1, b"x" * 129)),
        ("aggregate", packet(1, b"x" * 120, final=False) + packet(0, b"x" * 9)),
        ("binary", packet(2, b"INFO")),
        ("order", packet(0, b"INFO")),
        ("alphabet", packet(1, b"INFO\0")),
        ("empty", packet(1)),
        ("incomplete", packet(1, b"I", final=False)),
        ("stall", packet(1, b"INFO")[:-1]),
    ]:
        with accept(server) as client:
            session = status(client, session)
            client.raw(data)
            client.closed()
        print(f"ENDED case={reason}", flush=True)
    with accept(server) as client:
        session = status(client, session)
        require(client.receive(timeout=7) == (9, b"ok"), "missing idle ping")
        client.frame(10, b"ok")
        require(client.receive(timeout=7) == (9, b"ok"), "missing second ping")
        client.frame(10, b"wrong")
        client.closed(timeout=6)
    print("SILENCE pong=ok wrong=expired", flush=True)
    if drop:
        with accept(server) as client:
            session = status(client, session)
            print("DROP NOW", flush=True)
            observed = wait_for_drop(server, client)
            # Keep this socket alive until the new client proves its identity.
            with accept(server, greeting=packet(1, b"INFO")) as fresh:
                session = status(fresh, session, sent=True)
                fresh.send(f"SAY {session} 1 restored")
                fresh.expect("OK 1 restored")
                fresh.close()
            print(f"DROP previous={observed} recovery=ok", flush=True)
    for i in range(1, rounds + 1):
        with accept(server) as client:
            session = status(client, session)
            for seq in range(1, 21):
                client.send(f"SAY {session} {seq} steady")
                client.expect(f"OK {seq} steady")
            client.close()
        print(f"STEADY round={i} replies=20 close=ok", flush=True)
    print(f"PASS sessions={11 + 2 * int(drop) + rounds} steady={20 * rounds}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", required=True, help="Pi IPv4 address on the bench network")
    parser.add_argument("--rounds", type=int, default=5, choices=range(1, 101), metavar="1..100")
    parser.add_argument("--drop", action="store_true", help="wait for a USB DROP after the trials")
    args = parser.parse_args()
    with listen(args.bind) as server:
        run(server, args.rounds, args.drop)
