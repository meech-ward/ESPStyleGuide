"""Run beside the sensor on the Linux USB host. Read the join line from stdin once."""
import argparse
from contextlib import contextmanager, redirect_stdout
import fcntl
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parents[2] / "Bench"))
import bench

HOUR = 3_600_000
DURATION = 12 * HOUR


class Schedule:
    def __init__(self):
        self.boot = None
        self.first = None
        self.sequence = self.elapsed = self.released = 0
        self.next_status = self.commands = 0
        self.done = False
        self.ready = False
        self.confirmed = 0
        self.selected = False

    def __call__(self, port, line):
        if line.startswith("ROOM boot="):
            self.boot = line.split()[1][5:]
        elif line.startswith("STORE ready "):
            bench.require(line == "STORE ready depth=0 capacity=3969", "Expected an empty flash ring")
            self.ready = True
        elif line == "WIFI source=ok":
            self.selected = True
        elif line == "WIFI drop=ESP_OK":
            self.confirmed += 1
            bench.require(self.confirmed == self.commands, "Unexpected disconnect confirmation")
        elif sample := re.match(r"ROOM seq=(\d+) ms=(\d+) ", line):
            bench.require(self.ready and " archive=queued " in line, "Missing durable offer")
            seq, ms = map(int, sample.groups())
            bench.require(seq == self.sequence + 1, "Missing conversion")
            self.sequence = seq
            if self.first is None:
                self.first = ms
            self.elapsed = ms - self.first
        elif (event := bench.JOURNAL.fullmatch(line)) and event["event"] == "released":
            self.released += 1
            bench.require(event["boot"] == self.boot and int(event["seq"]) == self.released,
                          "Unexpected release identity")
            if not self.selected or int(event["depth"]) or self.released != self.sequence:
                return False
            if self.elapsed >= DURATION:
                bench.require(self.commands == self.confirmed == 12, "Incomplete outage schedule")
                self.done = True
                return True
            if self.commands < 12 and self.elapsed >= self.commands * HOUR + 60_000:
                bench.require(self.commands == self.confirmed, "Missing disconnect confirmation")
                port.write(b"\nHOLD\n" if self.commands in (0, 6) else b"\nDROP\n")
                self.commands += 1
            elif self.elapsed >= self.next_status:
                port.write(b"\nSTATUS\n")
                self.next_status = self.elapsed + 60_000
        return False


@contextmanager
def serial_port(tag):
    import serial
    bench.require(re.fullmatch(r"[a-f0-9]{16}", tag), "Check board digest")
    lock = Path.home() / "esp-bench" / (tag + ".lock")
    with lock.open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with serial.Serial(str(bench.locate(tag)), 115200, timeout=.25, write_timeout=2, exclusive=True) as port:
            yield port


def run(args, source):
    schedule = Schedule()
    request = dict(build=dict(elf=args.elf), receiver=str(args.receiver), ssid=args.ssid)
    with serial_port(args.id) as port, args.log.open("x", buffering=1) as stream, redirect_stdout(stream):
        bench.usb_reset(port)
        lines = bench.serial_lines(port, time.monotonic() + 12 * 3600 + 900)
        bench.capture_room(port, request, source, lines, observe=schedule)
        bench.require(schedule.done, "Timed out before final drain")
    return dict(boot=schedule.boot, span_ms=schedule.elapsed, released=schedule.released,
                confirmed=schedule.confirmed)


def options(description=__doc__):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--id", required=True, help="sensor board digest from bench.py list")
    parser.add_argument("--elf", required=True, help="verified durable monitor ELF digest")
    parser.add_argument("--receiver", type=IPv4Address, required=True)
    parser.add_argument("--ssid", required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    bench.require(re.fullmatch(r"[a-f0-9]{64}", args.elf), "Check firmware identity")
    bench.require(args.receiver.is_private and not (args.receiver.is_loopback or args.receiver.is_unspecified
                  or args.receiver.is_reserved or args.receiver.is_link_local), "Use the isolated Pi receiver")
    bench.require(args.ssid.isprintable() and 1 <= len(args.ssid.encode()) <= 32, "Invalid SSID")
    return args


if __name__ == "__main__":
    print(json.dumps(run(options(), sys.stdin.buffer)))
