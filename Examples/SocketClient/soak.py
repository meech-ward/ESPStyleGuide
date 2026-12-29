"""Long-running peer and offline checker for the isolated C6 client."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
import re
from statistics import median
from time import monotonic_ns, sleep

import peer
from peer import require


@dataclass(frozen=True)
class Plan:
    sessions: int = 101
    warmup: int = 20
    every: int = 5
    messages: int = 20
    interval_ms: int = 100

    def __post_init__(self):
        require(2 <= self.every < self.sessions and 0 <= self.warmup < self.sessions - self.every,
                "need a measured interruption and recovery")
        require(self.sessions % self.every, "end with a normal session to prove recovery")
        require(1 <= self.messages <= 1000 and 0 <= self.interval_ms <= 1000, "traffic settings")

    def header(self):
        return (f"READY soak=1 sessions={self.sessions} warmup={self.warmup} every={self.every} "
                f"messages={self.messages} interval_ms={self.interval_ms}")


@dataclass(frozen=True)
class Row:
    session: int
    heap: int
    minimum: int
    largest: int
    stack: int
    stale: int
    first_us: int
    end_us: int
    partial: bool
    rtts: tuple

    def line(self, index):
        return (f"LINK n={index} session={self.session} heap={self.heap} minimum={self.minimum} "
                f"largest={self.largest} stack={self.stack} stale={self.stale} first_us={self.first_us} "
                f"end_us={self.end_us} end={'partial' if self.partial else 'close'} "
                f"rtt_us={','.join(map(str, self.rtts))}")


def check(plan, index, row, previous):
    require(0 < row.session <= 0xffffffff and (not previous or row.session == previous.session + 1),
            "missed session or reboot")
    require(0 < row.minimum <= row.heap and 0 < row.largest <= row.heap and 0 < row.stack <= 6144,
            "invalid resources")
    if previous:
        require(row.minimum <= previous.minimum and row.stack <= previous.stack, "low water increased")
    require(row.partial == (index % plan.every == 0) and row.stale == int(bool(previous and previous.partial)),
            "interrupt or old-session refusal missing")
    require(len(row.rtts) == plan.messages and min(row.rtts) > 0 and max(row.rtts) <= 8_000_000,
            "missing or late reply")
    last = previous.end_us if previous else 0
    require(row.first_us >= last + row.rtts[0], "first reply overlaps previous session")
    required = sum(row.rtts[1:]) + (plan.messages - 1) * plan.interval_ms * 1000
    require(row.end_us >= row.first_us + required, "session shorter than recorded traffic")


def summary(plan, rows):
    require(len(rows) == plan.sessions, "missing session")
    digest = sha256((plan.header() + "\n").encode())
    for i, row in enumerate(rows, 1):
        digest.update((row.line(i) + "\n").encode())
    steady = rows[plan.warmup:]
    rtts = [us for row in steady for us in row.rtts]
    recoveries = [new.first_us - old.end_us for old, new in zip(rows, rows[1:]) if old.partial]
    start = rows[plan.warmup - 1].end_us if plan.warmup else 0
    return (f"PASS sessions={len(rows)} replies={len(rows)*plan.messages} recovered={len(recoveries)} "
            f"duration_us={rows[-1].end_us} recovery_max_us={max(recoveries)} "
            f"measured_replies={len(rtts)} measured_us={steady[-1].end_us-start} "
            f"median_us={median(rtts):.1f} max_us={max(rtts)} heap_first={steady[0].heap} "
            f"heap_last={steady[-1].heap} heap_low={min(r.heap for r in steady)} "
            f"minimum={steady[-1].minimum} largest_low={min(r.largest for r in steady)} "
            f"stack_low={steady[-1].stack} sha256={digest.hexdigest()}")


def run(server, plan):
    print(plan.header(), flush=True)
    rows = []
    previous = None
    for i in range(1, plan.sessions + 1):
        with peer.accept(server, timeout=30 if previous else 90) as client:
            if not previous:
                origin = monotonic_ns()
            client.send("INFO")
            match = re.fullmatch(r"INFO session=(\d+) heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)",
                                 client.text())
            require(match, "missing INFO")
            info = tuple(map(int, match.groups()))
            session = info[0]
            stale = int(bool(previous and previous.partial))
            if stale:
                client.send(f"SAY {previous.session} {plan.messages + 1} old")
                client.expect("STALE")
            times = []
            for seq in range(1, plan.messages + 1):
                if seq > 1:
                    sleep(plan.interval_ms / 1000)
                before = monotonic_ns()
                client.send(f"SAY {session} {seq} soak")
                client.expect(f"OK {seq} soak")
                received = monotonic_ns()
                times.append((received - before) // 1000)
                if seq == 1:
                    first = (received - origin) // 1000
            partial = i % plan.every == 0
            if partial:
                client.frame(1, f"SAY {session} {plan.messages + 1} unfinished".encode(), final=False)
                client.frame(9, b"queued")
                require(client.receive() == (10, b"queued"), "missing pong after fragment")
                # Exit the TCP context without a WebSocket close exchange.
            else:
                client.close()
        row = Row(*info, stale, first, (monotonic_ns() - origin) // 1000, partial, tuple(times))
        check(plan, i, row, previous)
        print(row.line(i), flush=True)
        rows.append(row)
        previous = row
    print(summary(plan, rows), flush=True)


def links(plan, lines):
    rows = []
    for i, line in enumerate(lines, 1):
        match = re.fullmatch(rf"LINK n={i} session=(\d+) heap=(\d+) minimum=(\d+) largest=(\d+) "
                             r"stack=(\d+) stale=([01]) first_us=(\d+) end_us=(\d+) "
                             r"end=(partial|close) rtt_us=([0-9,]+)", line)
        require(match, f"missing link {i}")
        fields = match.groups()
        row = Row(*map(int, fields[:8]), fields[8] == "partial", tuple(map(int, fields[9].split(","))))
        require(row.line(i) == line, f"noncanonical link {i}")
        check(plan, i, row, rows[-1] if rows else None)
        rows.append(row)
    return rows


def records(text):
    lines = text.splitlines()
    require(lines, "empty recording")
    header = re.fullmatch(r"READY soak=1 sessions=(\d+) warmup=(\d+) every=(\d+) messages=(\d+) "
                          r"interval_ms=(\d+)", lines[0])
    require(header, "missing plan")
    plan = Plan(*map(int, header.groups()))
    require(lines[0] == plan.header() and len(lines) == plan.sessions + 2, "changed length or plan")
    rows = links(plan, lines[1:-1])
    result = summary(plan, rows)
    require(lines[-1] == result, "inconsistent totals or changed records")
    return plan, rows


def replay(text):
    return summary(*records(text))


def bind_ip(value):
    address = IPv4Address(value)
    if address.is_unspecified or address.is_multicast or int(address) == 0xffffffff:
        raise argparse.ArgumentTypeError("supply the Pi's IPv4 address on the test network")
    return str(address)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bind", type=bind_ip)
    mode.add_argument("--replay", type=Path)
    for field in ("sessions", "warmup", "every", "messages", "interval_ms"):
        parser.add_argument("--" + field.replace("_", "-"), type=int, default=getattr(Plan, field))
    options = parser.parse_args()
    if options.replay:
        print(replay(options.replay.read_text()))
    else:
        plan = Plan(options.sessions, options.warmup, options.every, options.messages, options.interval_ms)
        with peer.listen(options.bind) as listener:
            run(listener, plan)
