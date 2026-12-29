"""Check certificate rejection, receiver repair without rejoining, then a Wi-Fi reconnect."""
from contextlib import redirect_stdout
from io import BytesIO
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, options, serial_port


class FutureClock:
    """Supply an invalid time to this C6 once. No machine clock or certificate changes."""
    def __init__(self, port):
        self.port = port

    def write(self, command):
        if match := re.fullmatch(rb"\nCLOCK (\d{10})\n", command):
            command = f"\nCLOCK {int(match[1]) + 32 * 86400}\n".encode()
        return self.port.write(command)


def exercise(args, source, port):
    request = dict(build=dict(elf=args.elf), receiver=str(args.receiver), ssid=args.ssid)
    join = BytesIO(source.readline(66))
    deadline = time.monotonic() + 300
    bench.usb_reset(port)
    first = bench.capture_room(FutureClock(port), dict(request, restart_at=4), join,
                               bench.serial_lines(port, deadline))
    bench.usb_reset(port)
    join.seek(0)
    bench.capture_room(port, dict(request, previous_boot=first, drop_after=20, drain_after=26),
                       join, bench.serial_lines(port, deadline))


def record(args, source):
    with serial_port(args.id) as port, args.log.open("x", buffering=1) as stream, redirect_stdout(stream):
        exercise(args, source, port)


if __name__ == "__main__":
    record(options(__doc__), sys.stdin.buffer)
