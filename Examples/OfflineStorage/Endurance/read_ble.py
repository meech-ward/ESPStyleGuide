"""Poll an already connected S3. Bracket each BLE read by complete monitor USB rows."""
import argparse
from pathlib import Path
import re
import time

from run import bench, serial_port

STOP_MS = 12 * 3600_000 - 45_000


class Cursor:
    def __init__(self, stream):
        self.stream = stream
        self.count = self.elapsed = 0
        self.first = None

    def refresh(self):
        while True:
            pos = self.stream.tell()
            line = self.stream.readline()
            if not line.endswith(b"\n"):
                self.stream.seek(pos)
                return self.count
            self.count += 1
            if match := re.match(rb"ROOM seq=\d+ ms=(\d+) ", line):
                ms = int(match[1])
                if self.first is None:
                    self.first = ms
                self.elapsed = ms - self.first


def capture(port, cursor, output):
    def command(name):
        print(f"COMMAND {name} after={cursor.refresh()}", file=output, flush=True)
        port.write(f"\n{name}\n".encode())
        for line in bench.serial_lines(port, time.monotonic() + 18):
            if line in ("END PASS", "END FAIL"):
                print(f"{line} after={cursor.refresh()}", file=output, flush=True)
                return
            if line.startswith(("READ ", "DOWN ", "CONNECTED ", "FAIL stage=", "rst:0x")):
                print(line, file=output, flush=True)
        raise SystemExit("No S3 command completion")

    start = time.monotonic()
    try:
        while time.monotonic() - start < 12 * 3600:
            cursor.refresh()
            bench.require(cursor.first is not None, "Start after the first monitor reading")
            if cursor.elapsed >= STOP_MS:
                break
            due = time.monotonic() + 30
            command("READ")
            time.sleep(max(0, due - time.monotonic()))
    finally:
        command("DISCONNECT")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True)
    parser.add_argument("--monitor", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    with serial_port(args.id) as port, args.monitor.open("rb") as source, args.log.open("x") as output:
        time.sleep(.2)
        port.reset_input_buffer()
        capture(port, Cursor(source), output)


if __name__ == "__main__":
    main()
