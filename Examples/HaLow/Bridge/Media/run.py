"""Pace an MPEG-TS program over UDP/RTP between two namespaces sharing a host clock."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import secrets
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time

from replay import NULL, PAYLOAD, RATES, due, inspect, require

PORT = 42342
HEADER = struct.Struct("!BBHII")


def now():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000


def header(seq, rate, ssrc):
    # RTP v2, MP2T (payload type 33), 16-bit sequence, 90 kHz timestamp.
    return HEADER.pack(0x80, 33, (ssrc + seq) & 0xffff,
                       (ssrc + seq * PAYLOAD * 720 // rate) & 0xffffffff, ssrc)


def send(host, port, rate, ssrc, start, count):
    data = sys.stdin.buffer.read()
    stamps = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for seq in range(count):
            payload = data[seq * PAYLOAD:(seq + 1) * PAYLOAD]
            datagram = header(seq, rate, ssrc) + payload
            deadline = start + due(seq, rate)
            while (wait := deadline - now()) > 0:
                time.sleep(wait / 1_000_000)
            stamps.append(now() - start)
            require(sock.sendto(datagram, (host, port)) == len(datagram), "Short datagram")
    print(json.dumps(stamps))


def receive(host, port, rate, ssrc, start, count, size):
    blocks = {}
    arrivals = []
    until = start + due(count, rate) + 2_000_000
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((host, port))
        print(sock.getsockname()[1], flush=True)
        while (left := until - now()) > 0 and len(blocks) < count:
            sock.settimeout(left / 1_000_000)
            try:
                packet, peer = sock.recvfrom(2048)
            except socket.timeout:
                break
            stamp = now()
            if stamp > until:
                break
            require(peer[0] == ("127.0.0.1" if host == "127.0.0.1" else "192.0.2.2")
                    and len(packet) > HEADER.size, "Unexpected peer or short packet")
            seq = (HEADER.unpack_from(packet)[2] - ssrc) & 0xffff
            require(seq < count and packet[:HEADER.size] == header(seq, rate, ssrc), "Wrong RTP stream")
            payload = packet[HEADER.size:]
            require(len(payload) == min(PAYLOAD, size - seq * PAYLOAD), "Wrong payload size")
            blocks.setdefault(seq, payload)
            arrivals.append((seq, stamp - start))
    print(json.dumps(arrivals), flush=True)
    sys.stdout.buffer.write(b"".join(blocks.get(i, NULL) for i in range(count))[:size])


def run(args, data):
    size, rate = len(data), args.kbps
    require(0 < size <= 12_000_000 and not size % 188 and all(b == 0x47 for b in data[::188]),
            "Use a short MPEG transport stream")
    count = (size + PAYLOAD - 1) // PAYLOAD
    require(due(count, rate) <= 25_000_000, "Input too long for rate")
    host = "127.0.0.1" if args.loopback else "192.0.2.1"
    start, ssrc = now() + (3_000_000 if args.loopback else 2_000_000), secrets.randbits(32)
    timeout = 12 + due(count, rate) / 1_000_000

    def worker(pid, role, port):
        prefix = ["nsenter", "-t", str(pid), "--net"] if pid else []
        return prefix + [sys.executable, "-B", str(Path(__file__).resolve()), role, host,
                         *map(str, (port, rate, ssrc, start, count))]

    listen = worker(args.listener, "--rx", 0 if args.loopback else PORT) + [str(size)]
    with tempfile.TemporaryFile() as output, subprocess.Popen(listen, stdout=subprocess.PIPE) as rx:
        try:
            require(select.select([rx.stdout], [], [], 5)[0], "Receiver startup expired")
            port = int(rx.stdout.readline())
            # The receiver writes its trace and payload only after the packet loop.
            with subprocess.Popen(worker(args.sender, "--tx", port), stdin=subprocess.PIPE,
                                  stdout=output) as tx:
                try:
                    tx.communicate(input=data, timeout=timeout)
                    require(tx.returncode == 0, "Sender failed")
                    received, _ = rx.communicate(timeout=6)
                    require(rx.returncode == 0, "Receiver failed")
                finally:
                    if tx.poll() is None:
                        tx.kill()
            output.seek(0)
            sent = json.load(output)
        finally:
            if rx.poll() is None:
                rx.kill()
    events, _, program = received.partition(b"\n")
    require(len(program) == size, "Truncated capture")
    trace = dict(format=1, network="loopback" if args.loopback else "ethernet",
                 kbps=rate, bytes=size, original=sha256(data).hexdigest(),
                 received=sha256(program).hexdigest(), tx_us=sent, rx=json.loads(events))
    trace["stats"] = inspect(trace)
    print(json.dumps(trace, separators=(",", ":")), flush=True)
    sys.stdout.buffer.write(program)
    require(trace["stats"]["received"] > 0, "No packets received")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listener", type=int, nargs="?")
    parser.add_argument("sender", type=int, nargs="?")
    parser.add_argument("--loopback", action="store_true")
    parser.add_argument("--kbps", type=int, choices=RATES, required=True)
    args = parser.parse_args()
    if args.loopback:
        require(args.listener is None and args.sender is None, "Omit PIDs with loopback")
    else:
        require(all(p and p > 0 for p in (args.listener, args.sender)), "Two namespace PIDs required")
        require(len({Path(f"/proc/{pid}/ns/net").stat().st_ino
                     for pid in (args.listener, args.sender, "self")}) == 3, "Use distinct namespaces")
    run(args, sys.stdin.buffer.read(12_000_001))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--rx"]:
        receive(sys.argv[2], *map(int, sys.argv[3:]))
    elif sys.argv[1:2] == ["--tx"]:
        send(sys.argv[2], *map(int, sys.argv[3:]))
    else:
        main()
