"""Validate transient test-pattern JPEG and 1 kHz tone packets without saving media."""

import argparse
import base64
import hashlib
import secrets
from contextlib import contextmanager
import socket
import struct
import time

TONE = struct.pack("<16h", 0, 1531, 2828, 3696, 4000, 3696, 2828, 1531,
                   0, -1531, -2828, -3696, -4000, -3696, -2828, -1531) * 20
# A credit pays for one record, including END. A standard combined run has at most 141 records.
CASES = {
    "audio": ("A", 160),
    "video": ("V", 1),
    "four": ("V", 4),
    "brief": ("B", 4),
    "pause": ("B", 4),
    "long": ("L", 4),
    "tail": ("A", 4),
    "slow": ("V", 160),
    "cancel": ("B", 4),
    "both": ("B", 160),
    "idle": ("A", 1),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_jpeg(frame):
    require(frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"), "JPEG boundaries")
    # Baseline SOF0 gives height and width. Only check headers, never render pixels.
    pos = 2
    while pos + 10 < len(frame) and frame[pos] == 255:
        marker = frame[pos + 1]
        length, = struct.unpack_from(">H", frame, pos + 2)
        if length < 2 or pos + 2 + length > len(frame):
            break
        if marker == 0xc0:
            require(length >= 8 and struct.unpack_from(">HH", frame, pos + 5) == (240, 320),
                    "JPEG size")
            return
        if marker == 0xda:
            break
        pos += length + 2
    raise ValueError("missing baseline JPEG header")


def record(stream):
    header = stream.readline(512)
    require(header.endswith(b"\n"), "missing or incomplete header")
    if header.startswith(b"END "):
        fields = header.decode("ascii").split()[1:]
        return {k: int(v) for k, v in (item.split("=", 1) for item in fields)}
    kind, seq, age, count = header.split()
    seq, age, count = int(seq), int(age), int(count)
    require(kind in (b"A", b"V") and 0 < count <= 65536 and age >= 0, "invalid header")
    payload = stream.read(count)
    require(len(payload) == count, "truncated payload")
    if kind == b"V":
        check_jpeg(payload)
    else:
        require(payload == TONE, "unexpected audio")
    return kind.decode(), seq, age, count


def reconcile(sequences, total, sent, lost):
    expected = 0
    gaps = 0
    for seq in sequences:
        require(expected <= seq < total, "repeated, reversed or out-of-range sequence")
        gaps += seq - expected
        expected = seq + 1
    trailing = total - expected
    require(len(sequences) == sent and gaps + trailing == lost, "loss not explained")
    return trailing


def finish(name, mode, rows, end):
    print(name, *(f"{key}={value}" for key, value in end.items()), flush=True)
    require(end["mic"] == end["camera"] == end["dma"] == 0, "sensor or DMA error")
    batches = 2 if mode == "L" else 1
    require(end["acquired"] == end["returned"] == (0 if mode == "A" else batches * 40), "frame count")
    require(end["blocks"] == (0 if mode == "V" else batches * 100), "audio block count")
    require(end["slots"] == 3, "stranded preview slot")
    for kind, total, sent, lost in (("A", "blocks", "audio", "dropped"),
                                    ("V", "acquired", "video", "replaced")):
        track = [r for r in rows if r[0] == kind]
        tail = reconcile([r[1] for r in track],
                         end[total], end[sent], end[lost])
        if not end[total]:
            continue
        require(track, "no data for active track")
        ages = sorted(r[2] for r in track)
        print(f"{name} {kind} received={len(track)} bytes={sum(r[3] for r in track)} "
              f"tail={tail} presend_p95_us={ages[(95 * len(ages) - 1) // 100]} "
              f"presend_max_us={ages[-1]}", flush=True)
        if name == "tail":
            require(len(track) == 4 and tail == 96, "producer did not finish during stall")
    if name in ("pause", "long"):
        require(end["dropped"] > 0 and end["replaced"] > 0, "pause did not stress both queues")


class WebSocket:
    """Binary messages for this local test only. No fragments, extensions or ping."""
    def __init__(self, host, sock, stream):
        self.sock, self.stream = sock, stream
        key = base64.b64encode(secrets.token_bytes(16))
        guid = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        expected = base64.b64encode(hashlib.sha1(key + guid).digest())
        sock.sendall(b"GET /stream HTTP/1.1\r\nHost: " + host.encode("ascii") +
                     b":8124\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n")
        require(stream.readline(256).startswith(b"HTTP/1.1 101 "), "upgrade status")
        headers = {}
        for _ in range(16):
            line = stream.readline(256)
            if line == b"\r\n":
                break
            field, value = line.split(b":", 1)
            headers[field.lower()] = value.strip()
        require(headers.get(b"sec-websocket-accept") == expected, "upgrade acknowledgement")

    def sendall(self, data):
        require(len(data) == 1, "expected one command byte")
        mask = secrets.token_bytes(4)
        self.sock.sendall(b"\x82\x81" + mask + bytes([data[0] ^ mask[0]]))

    def read(self, limit):
        head = self.stream.read(2)
        if not head:
            return b""
        require(len(head) == 2 and head[0] in (0x82, 0x88) and head[1] < 128, "binary frame")
        size = head[1]
        if size == 126:
            size, = struct.unpack("!H", self.stream.read(2))
        elif size == 127:
            size, = struct.unpack("!Q", self.stream.read(8))
        require(size <= limit, "oversize WebSocket message")
        data = self.stream.read(size)
        require(len(data) == size, "truncated WebSocket message")
        if head[0] == 0x88:
            self.sock.sendall(b"\x88\x80" + secrets.token_bytes(4))
            return b""
        return data

    readline = read


@contextmanager
def connect(host, transport, slow=False):
    port = 8124 if transport == "ws" else 8123
    with socket.create_connection((host, port), timeout=8) as sock, sock.makefile("rb") as stream:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if slow:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        if transport == "ws":
            channel = WebSocket(host, sock, stream)
            yield channel, channel
        else:
            yield sock, stream


def begin(sock, stream, mode):
    sock.sendall(mode.encode())
    require(stream.readline(32) == b"BEGIN\n", "no session start")


def idle(host, transport):
    # An idle client must lose ownership after four seconds. Keep its socket
    # open while starting a new session on the other transport.
    other = "tcp" if transport == "ws" else "ws"
    with connect(host, transport) as (old, stale):
        begin(old, stale, "A")
        time.sleep(4.4)
        with connect(host, other) as (new, active):
            begin(new, active, "A")
            try:
                old.sendall(b"\x01")
                require(not stale.readline(128), "stale viewer retained control")
            except (BrokenPipeError, ConnectionResetError):
                pass
            new.sendall(b"\x01")
            require(record(active)[0] == "A", "stale disconnect cancelled new stream")
    print("idle takeover and stale close passed", flush=True)
    time.sleep(.2)


def run(host, name, transport):
    print(f"CASE {transport} {name}", flush=True)
    if name == "idle":
        return idle(host, transport)
    mode, grant = CASES[name]
    with connect(host, transport, name == "slow") as (sock, stream):
        begin(sock, stream, mode)
        started = time.monotonic_ns()
        if name == "tail":
            time.sleep(2.65)
        remaining = 0
        rows = []
        resume = None
        stall = {"brief": .1, "pause": .5, "long": 2}.get(name)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if not remaining:
                if stall and len(rows) == 32:
                    time.sleep(stall)
                    resume = time.monotonic_ns()
                sock.sendall(bytes([grant]))
                remaining = grant
            if name == "slow" and len(rows) == 4:
                time.sleep(.5)
            item = record(stream)
            remaining -= 1
            if isinstance(item, dict):
                print(f"receiver_us={(time.monotonic_ns() - started) // 1000}", flush=True)
                if stall:
                    require(len(rows) > 32 and resume is None, "missing post-stall video")
                finish(name, mode, rows, item)
                if transport == "ws":
                    require(not stream.read(125), "expected WebSocket close")
                return
            rows.append(item)
            if name == "cancel" and len(rows) == 24:
                print("cancel closing after 24 records", flush=True)
                return
            if resume and item[0] == "V":
                delay = (time.monotonic_ns() - resume) // 1000
                print(f"{name} first_returned_video_us={delay} presend_us={item[2]}", flush=True)
                resume = None
        raise TimeoutError("test exceeded session deadline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--transport", choices=("tcp", "ws", "both"), default="tcp")
    args = parser.parse_args()
    if args.repeat < 1 or any(c not in CASES for c in args.cases):
        parser.error("choose a positive repeat count and cases from " + ", ".join(CASES))
    for _ in range(args.repeat):
        for transport in (("tcp", "ws") if args.transport == "both" else (args.transport,)):
            for case in args.cases or CASES:
                run(args.host, case, transport)
                if case == "cancel":
                    time.sleep(.3)
    print("SenseStream PASS")
