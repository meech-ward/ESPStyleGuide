"""Send synthetic 20 ms PCM blocks between two network namespaces on one host."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time

from replay import PERIOD, SAMPLES, require, start_lead, summarize


HEADER = struct.Struct("!QI")
PCM = struct.Struct(f"<{SAMPLES}h")


def packet(run, seq):
    # A deterministic ramp of signed 16-bit samples. Only the header uses network byte order.
    start = seq * SAMPLES
    return HEADER.pack(run, seq) + PCM.pack(*((start + i) % 65536 - 32768 for i in range(SAMPLES)))


def valid_seq(data, run, count):
    if len(data) != HEADER.size + PCM.size:
        return None
    session, seq = HEADER.unpack_from(data)
    if session != run or seq >= count or data != packet(run, seq):
        return None
    return seq


def now():
    # Some older macOS Python versions offset monotonic_ns separately per process.
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000


def wait_until(deadline):
    while True:
        left = deadline - now()
        if left <= 0:
            return
        time.sleep(left / 1_000_000)


def send(sock, peer, run, start, count):
    sock.setblocking(False)
    events = []
    for seq in range(count):
        data = packet(run, seq)
        due = start + seq * PERIOD
        wait_until(due)
        stamp = now()
        # Don't burst all old blocks after a scheduling stall.
        if stamp >= due + PERIOD:
            status = -1
        else:
            try:
                require(sock.sendto(data, peer) == len(data), "Short UDP write")
                status = 0
            except OSError as error:
                status = error.errno
        events.append([stamp - start, status])
    return {"events": events}


def receive(sock, peer, run, start, count, pause_ms):
    stop = start + count * PERIOD + 1_000_000
    stall = start + count // 3 * PERIOD if pause_ms else stop
    pause = []
    events = []
    rejected = 0
    while True:
        stamp = now()
        if stamp >= stop:
            break
        if stamp >= stall:
            wait_until(stamp + pause_ms * 1000)
            pause = [stamp - start, now() - start]
            stall = stop
            continue
        sock.settimeout((stall - stamp) / 1_000_000)
        try:
            data, source = sock.recvfrom(65536)
        except socket.timeout:
            continue
        stamp = now()
        if stamp >= stop:
            break
        seq = valid_seq(data, run, count) if source == peer else None
        if seq is None:
            rejected += 1
        else:
            require(len(events) < 2 * count, "Excess datagrams")
            events.append([seq, stamp - start])
    return {"events": events, "pause": pause, "rejected": rejected}


def endpoint(role, path, run, start, count, pause_ms):
    rx = ("127.0.0.1" if path == "loopback" else "192.0.2.1", 42420)
    tx = ("127.0.0.1" if path == "loopback" else "192.0.2.2", 42421)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(rx if role == "rx" else tx)
        ready = now() - start
        require(ready < 0, "Missed common start")
        if role == "rx":
            result = receive(sock, tx, run, start, count, pause_ms)
        else:
            result = send(sock, rx, run, start, count)
        result.update(run=run, ready=ready, stop=now() - start)
        print(json.dumps(result, separators=(",", ":")))


def measure(listener, sender, seconds, pause_ms, with_origin=False):
    path = "loopback" if listener is None else "tagged"
    if path == "tagged":
        require(listener > 0 and sender > 0, "Expected positive namespace PIDs")
        require(not Path(f"/proc/{listener}/ns/net").samefile(f"/proc/{sender}/ns/net"),
                "Both PIDs share the same namespace")
    run = secrets.randbits(63) or 1
    count = seconds * (1_000_000 // PERIOD)
    trace = dict(format=1, path=path, run=run, count=count, pause_ms=pause_ms)
    with ExitStack() as stack:
        jobs = []
        start = now() + start_lead(path)
        if with_origin:
            trace["origin_us"] = start
        try:
            for role, pid in (("rx", listener), ("tx", sender)):
                prefix = ["nsenter", "-t", str(pid), "--net"] if pid else []
                cmd = prefix + [sys.executable, "-B", str(Path(__file__).resolve()), "--worker",
                                role, path, str(run), str(start), str(count), str(pause_ms)]
                output = stack.enter_context(tempfile.TemporaryFile())
                jobs.append((role, subprocess.Popen(cmd, stdout=output), output))
            for role, child, output in jobs:
                timeout = (start - now()) / 1_000_000 + seconds + 6
                require(child.wait(timeout=timeout) == 0, f"{role} failed")
                output.seek(0)
                trace[role] = json.load(output)
        finally:
            for _, child, _ in jobs:
                if child.poll() is None:
                    child.kill()
                child.wait()
    trace["stats"] = summarize(trace)
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listener", type=int, nargs="?")
    parser.add_argument("sender", type=int, nargs="?")
    parser.add_argument("--loopback", action="store_true", help="use 127.0.0.1 instead of namespace PIDs")
    parser.add_argument("--with-origin", action="store_true", help="include host monotonic origin for a combined run")
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument("--pause-ms", type=int, default=0)
    args = parser.parse_args()
    if (args.listener is None) != args.loopback or (args.sender is None) != args.loopback:
        parser.error("Supply both namespace PIDs or use --loopback")
    if not 1 <= args.seconds <= 90 or not 0 <= args.pause_ms <= 500:
        parser.error("Choose 1..90 seconds and 0..500 ms receiver pause")
    try:
        result = measure(args.listener, args.sender, args.seconds, args.pause_ms, args.with_origin)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Audio trial failed: {exc}\n")
    print(json.dumps(result, separators=(",", ":")))
    if result["stats"]["received"] == 0:
        parser.exit(1, "No valid deliveries. Capture retained.\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        endpoint(sys.argv[2], sys.argv[3], *map(int, sys.argv[4:]))
    else:
        main()
