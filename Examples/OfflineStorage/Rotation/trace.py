"""Run the full-queue capture with timestamps from the durable-trace profile."""
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Backlog"))
from capture import bench, options, record


APPEND = re.compile(r"APPEND seq=(\d+) begin_us=(\d+) end_us=(\d+) erases=([01])")


def now_us():
    return time.monotonic_ns() // 1000


class Trace:
    def __init__(self, port, writes, stamps):
        self.port = port
        self.writes = writes
        self.stamps = stamps
        self.rotate = self.request = None
        self.start = self.stop = self.due = 0

    def read_until(self, **kwargs):
        # Only the reader writes a STAMP, after each complete console
        # command. At most one is outstanding, even during long flash calls.
        now = now_us()
        if self.request is None and max(self.due, self.start) <= now < self.stop:
            self.request = now
            self.port.write(b"\nSTAMP\n")
            self.due = now + 120_000
        return self.port.read_until(**kwargs)

    def lines(self, deadline):
        for line in bench.serial_lines(self, deadline):
            if match := APPEND.fullmatch(line):
                print(line, file=self.writes, flush=True)
                if match[4] == "1":
                    self.rotate = int(match[1])
                continue
            if stamp := re.fullmatch(r"WIFI stamp_us=(\d+)", line):
                bench.require(self.request is not None, "Unexpected timestamp")
                print(f"{self.request},{now_us()},{stamp[1]}", file=self.stamps, flush=True)
                self.request = None
                continue
            if sample := re.match(r"ROOM seq=(\d+) ", line):
                # Include both the next rotation and the plain append three
                # conversions after a rotation. Anticipate a roughly 4.74 s gap.
                if self.rotate and int(sample[1]) + 1 - self.rotate in (3, 63):
                    self.start = now_us() + 3_300_000
                    self.stop = self.start + 3_000_000
            yield line


def observe(port, deadline):
    with open("writes", "x") as writes, open("stamps", "x") as stamps:
        port.timeout = .04
        yield from Trace(port, writes, stamps).lines(deadline)


if __name__ == "__main__":
    record(options(__doc__), sys.stdin.buffer, observe_lines=observe)
