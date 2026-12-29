"""Run the dedicated full-queue test after preloading the sensor C6. Join line on stdin."""
from contextlib import redirect_stdout
from pathlib import Path
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, options, serial_port


class Drain:
    def __init__(self):
        self.live_boot = None
        self.last = self.empty = self.released = self.rejected = 0
        self.full = False
        self.done = False

    def __call__(self, port, line):
        if line.startswith("ROOM boot="):
            self.live_boot = line.split()[1][5:]
        elif line.startswith("STORE ready "):
            bench.require(line == "STORE ready depth=3969 capacity=3969", "Expected the entire preload")
            self.full = True
        elif line.startswith("STORE rejected "):
            bench.require(self.full and not self.released, "Unexpected rejection after recovery")
            self.rejected += 1
        elif line.startswith("ROOM seq="):
            self.last += 1
            bench.require(line.startswith(f"ROOM seq={self.last} ") and " archive=queued " in line,
                          "Missing conversion or RAM admission")
        elif (row := bench.JOURNAL.fullmatch(line)) and row["event"] == "released":
            self.released += 1
            if row["depth"] == "0" and row["boot"] == self.live_boot and int(row["seq"]) == self.last:
                self.empty += 1
                self.done = self.empty >= 7
            if not self.done and self.released % 100 == 1:
                port.write(b"\nSTATUS\n")
        return self.done


def record(args, source, *, observe_lines=None):
    schedule = Drain()
    request = dict(build=dict(elf=args.elf), receiver=str(args.receiver), ssid=args.ssid)
    with serial_port(args.id) as port, args.log.open("x", buffering=1) as stream, redirect_stdout(stream):
        bench.usb_reset(port)
        reader = observe_lines or bench.serial_lines
        lines = reader(port, time.monotonic() + 3 * 3600)
        # Delay the first upload until the live path has seen twelve refusals.
        bench.capture_room(port, request, source, lines, observe=schedule, wait_for_rejections=12)
        bench.require(schedule.done and schedule.released == 3969 + schedule.last - schedule.rejected,
                      "Missing final drain")
    print(f"Released {schedule.released}, rejected {schedule.rejected} live offers")


if __name__ == "__main__":
    record(options(__doc__), sys.stdin.buffer)
