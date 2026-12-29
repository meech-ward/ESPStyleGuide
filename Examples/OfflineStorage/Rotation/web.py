"""Time GET /api from the isolated Pi during C6 flash sector rotation.

Headerless CSV: start_us,end_us,boot,sequence,uptime_ms,age_ms,revision.
Both timestamps are Pi monotonic time. A zero boot means a failed attempt.
A real boot with zero sequence and age means the first sample is pending.
"""
import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import time
from typing import NamedTuple


class Sample(NamedTuple):
    boot: str
    sequence: int
    uptime_ms: int
    age_ms: int
    revision: int


FAILED = Sample("0" * 16, 0, 0, 0, 0)
CADENCE_MS = 4740
HALF_WINDOW_US = 900_000


def decode(body):
    fields = json.loads(body)
    if not isinstance(fields, dict):
        raise ValueError("Missing monitor snapshot")

    def number(name, maximum):
        value = fields.get(name)
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError("Invalid monitor number")
        return value

    boot = fields.get("boot")
    if not isinstance(boot, str) or not re.fullmatch("[0-9a-f]{16}", boot) or boot == FAILED.boot:
        raise ValueError("Invalid boot")
    sequence = number("sequence", 0xffffffff)
    uptime = number("uptime_ms", 2**63 - 1)
    revision = number("revision", 0xffffffff)
    if not revision or not sequence and fields.get("age_ms", -1) is not None:
        raise ValueError("Invalid snapshot")
    return Sample(boot, sequence, uptime, number("age_ms", uptime) if sequence else 0, revision)


def next_poll(start, end, sample, first):
    """Predict only one conversion ahead. Never extrapolate a whole sector."""
    steady = max(start + 1_000_000, end)
    if first is None or not sample.sequence:
        return steady
    offset = sample.sequence - first
    captured_ms = sample.uptime_ms - sample.age_ms
    if offset >= 0 and offset % 63 in (0, 3):
        target_ms = captured_ms
    elif offset >= -1 and (offset + 1) % 63 in (0, 3):
        target_ms = captured_ms + CADENCE_MS
    else:
        return steady

    # The snapshot was taken somewhere inside this request. Its midpoint
    # is a scheduling estimate only. Keep both original times for analysis.
    center = (start + end) // 2 + (target_ms - sample.uptime_ms) * 1000
    if end < center - HALF_WINDOW_US:
        return min(steady, center - HALF_WINDOW_US)
    if end < center + HALF_WINDOW_US:
        return max(start + 20_000, end)
    return steady


def positive(text):
    if not re.fullmatch(r"[0-9]{1,10}", text) or not 0 < int(text) <= 0xffffffff:
        raise argparse.ArgumentTypeError("Expected a positive integer")
    return int(text)


def read_schedule(path):
    try:
        value = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return None  # The USB observer can publish the first rotation later.
    return positive(value) if value else None


def now_us():
    return time.monotonic_ns() // 1000


def capture(client, seconds, log, first=None, schedule=None):
    stop = now_us() + seconds * 1_000_000
    boot = None
    while now_us() < stop:
        start = now_us()
        try:
            client.request("GET", "/api")
            with client.getresponse() as response:
                if response.length is None or response.length > 1024:
                    raise HTTPException("Expected a short response with Content-Length")
                body = response.read()
                end = now_us()
                sample = decode(body) if response.status == 200 else FAILED
        except (OSError, HTTPException, ValueError):
            end = now_us()
            sample = FAILED
        print(start, end, *sample, sep=",", file=log, flush=True)
        if sample == FAILED:
            client.close()  # HTTPConnection will reconnect on the next request.
            due = end + 1_000_000
        else:
            if boot is not None and sample.boot != boot:
                raise SystemExit("Monitor restarted during capture")
            boot = sample.boot
            if schedule is not None:
                first = read_schedule(schedule)
            due = next_poll(start, end, sample, first)
        delay = min(stop, due) - now_us()
        if delay > 0:
            time.sleep(delay / 1_000_000)


def source(text):
    try:
        addr = IPv4Address(text)
        if any(addr in IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            return str(addr)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use the monitor's private IPv4 address")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=source)
    parser.add_argument("--seconds", type=positive, default=10800)
    parser.add_argument("--log", required=True, type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--first", type=positive, help="First observed slow save sequence")
    group.add_argument("--schedule", type=Path, help="File containing that sequence once known")
    options = parser.parse_args()
    try:
        with options.log.open("x", encoding="ascii") as log, \
                closing(HTTPConnection(options.source, timeout=3)) as client:
            capture(client, options.seconds, log, options.first, options.schedule)
    except (OSError, UnicodeError, argparse.ArgumentTypeError):
        raise SystemExit("Check the capture file and rotation schedule") from None


if __name__ == "__main__":
    main()
