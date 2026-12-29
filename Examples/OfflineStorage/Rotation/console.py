"""Time S3 BLE read and same-value edit bursts against live monitor samples."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parent.parent / "Endurance"))
from run import bench, serial_port

BOOT = re.compile(r"ROOM boot=([a-f0-9]{16}) storage=-?\d+ station=0 elf=[a-f0-9]{64}")
APPEND = re.compile(r"APPEND seq=([1-9]\d*) begin_us=\d+ end_us=\d+ erases=([01])")
BEGIN = re.compile(r"BEGIN target=(?P<target>\d+) command=(?P<command>CONNECT|DISCONNECT|READ|SET)"
                   r"(?: ppm=(?P<ppm>\d+))? start_us=(?P<start_us>\d+)")
END = re.compile(r"END (?P<result>PASS|FAIL) end_us=(?P<end_us>\d+)")
READ = re.compile(
    r"READ boot=(?P<boot>[a-f0-9]{16}) revision=(?P<revision>\d+) limit=(?P<limit>-?\d+) "
    r"default=(?P<default>[01]) ppm=(?P<ppm>-?\d+) fault=(?P<fault>[01]) "
    r"warning=(?P<warning>unavailable|disabled|normal|pending|active|awaiting|stale) "
    r"latest=(?P<latest>none|saved|rejected|conflict|busy|failed|uncertain) "
    r"storage_fault=(?P<storage_fault>[01]) uncertain=(?P<uncertain>[01]) "
    r"armed=(?P<armed>[01]) roundtrip_us=(?P<roundtrip_us>[1-9]\d*)")
SET = re.compile(r"SET ppm=(?P<ppm>\d+) att=(?P<att>\d+) roundtrip_us=(?P<roundtrip_us>[1-9]\d*)")
OTHER = re.compile(
    r"CONNECTED target=RoomAir|DOWN reason=\d+|SET needs=READ|ABORT session_lost check_setting_before_retry"
    r"|FAIL stage=(?:scan|connect|discovery_start|discovery|discovery_end|read_start|read|decode|"
    r"offline|write_start|write_unconfirmed) status=-?\d+")


def now_us():
    return time.monotonic_ns() // 1000


def complete_lines(stream):
    while True:
        position = stream.tell()
        line = stream.readline()
        if not line.endswith(b"\n"):
            stream.seek(position)  # The writer may still be completing this row.
            return
        yield line.rstrip(b"\r\n").decode("ascii", "replace")


class Schedule:
    def __init__(self):
        self.boot = self.first = None
        self.sequence = self.observed_us = 0

    def update(self, monitor, writes):
        for line in complete_lines(monitor):
            if line.startswith("ROOM boot="):
                boot = BOOT.fullmatch(line)
                bench.require(not self.boot and boot and int(boot[1], 16), "Unexpected monitor boot")
                self.boot = boot[1]
            elif line.startswith("ROOM seq="):
                row = bench.ROOM_ROW.fullmatch(line)
                bench.require(self.boot and row and int(row["sample"]) == self.sequence + 1,
                              "Expected the next monitor conversion")
                self.sequence += 1
                self.observed_us = now_us()
            elif line.startswith("ROOM BLE unavailable="):
                raise SystemExit("Monitor BLE unavailable")

        if self.first is None and writes is not None:
            for line in complete_lines(writes):
                row = APPEND.fullmatch(line)
                bench.require(row, "Malformed append evidence")
                if row[2] == "1":
                    self.first = int(row[1])
                    break

    def due_us(self):
        # Forecast one sample ahead. The first erase establishes the phase.
        if self.first is not None:
            offset = self.sequence + 1 - self.first
            if offset >= 3 and offset % 63 in (0, 3):
                return self.observed_us + 3_800_000
        return None


class Console:
    def __init__(self, port, log, boot):
        self.port, self.log, self.boot = port, log, boot
        self.pending = False

    def command(self, name, target=0, ppm=None):
        bench.require(not self.pending, "Previous S3 command still outstanding")
        request = name if ppm is None else f"SET {ppm}"
        data = f"\n{request}\n".encode("ascii")
        label = name if ppm is None else f"SET ppm={ppm}"
        self.pending = True
        start = now_us()
        written = self.port.write(data)
        print(f"BEGIN target={target} command={label} start_us={start}", file=self.log, flush=True)
        bench.require(written == len(data), "Incomplete S3 command")
        rows = []
        malformed = False
        for line in bench.serial_lines(self.port, time.monotonic() + 25):
            if line in ("END PASS", "END FAIL"):
                end = now_us()
                self.pending = False
                print(f"{line} end_us={end}", file=self.log, flush=True)
                break
            if READ.fullmatch(line) or SET.fullmatch(line) or OTHER.fullmatch(line):
                print(line, file=self.log, flush=True)
                rows.append(line)
            elif line.startswith(("READ ", "SET ")):
                malformed = True
        else:
            raise SystemExit("No S3 command completion")

        bench.require(not malformed, "Malformed S3 result")
        reads = [r for row in rows if (r := READ.fullmatch(row))]
        bench.require(all(r["boot"] == self.boot for r in reads), "Unexpected BLE monitor boot")
        if line == "END FAIL":
            return None
        bench.require(sum(row.startswith("SET ") for row in rows) == int(name == "SET"),
                      "Unexpected SET result count")
        if name == "CONNECT":
            bench.require(len(reads) == 1 and reads[0]["armed"] == "0" and
                          rows[-1] == "CONNECTED target=RoomAir", "Missing initial monitor read")
        elif name == "READ":
            # An automatic reconnect can prepend an unarmed read. Never use it for SET.
            explicit = [r for r in reads if r["armed"] == "1"]
            bench.require(len(explicit) == 1 and explicit[0][0] == rows[-1], "Expected one armed read")
            row = explicit[0]
            limit = int(row["limit"])
            bench.require((limit == 0 or 400 <= limit <= 5000) and int(row["revision"]) > 0 and
                          row["uncertain"] == row["storage_fault"] == "0" and row["latest"] in ("none", "saved"),
                          "Cannot confirm the current limit")
            return limit
        elif name == "SET":
            reply = SET.fullmatch(rows[-1]) if rows else None
            bench.require(reply and int(reply["ppm"]) == ppm and reply["att"] == "0",
                          "Unexpected SET confirmation")
        return True

    def burst(self, target, until, running):
        while now_us() < until and running():
            limit = self.command("READ", target)
            if limit is None or not running():
                return
            if not self.command("SET", target, limit):
                return


def capture(port, monitor, writes, log):
    deadline = now_us() + 3 * 3600 * 1_000_000
    done = monitor.with_name("captured.json")

    def running():
        return now_us() < deadline and not done.exists()

    schedule = Schedule()
    console = None
    last = 0
    with ExitStack() as files:
        source = saves = None
        try:
            while running():
                if source is None:
                    if not monitor.exists():
                        time.sleep(.05)
                        continue
                    source = files.enter_context(monitor.open("rb"))
                if saves is None and writes.exists():
                    saves = files.enter_context(writes.open("rb"))
                schedule.update(source, saves)
                if schedule.sequence and console is None:
                    console = Console(port, log, schedule.boot)
                    bench.require(console.command("CONNECT"), "S3 connection failed")
                    continue
                target = schedule.sequence + 1
                due = schedule.due_us()
                if due is not None and target > last and now_us() >= due:
                    console.burst(target, due + 1_800_000, running)
                    last = target
                    continue
                time.sleep(.02)
        finally:
            # A timeout leaves a command in flight. Never enqueue a second one behind it.
            if console is not None and not console.pending:
                bench.require(console.command("DISCONNECT"), "S3 disconnect failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="S3 USB digest from bench.py list")
    parser.add_argument("--monitor", required=True, type=Path)
    parser.add_argument("--writes", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    args = parser.parse_args()
    with serial_port(args.id) as port, args.log.open("x", encoding="ascii") as log:
        time.sleep(.2)
        port.reset_input_buffer()
        capture(port, args.monitor, args.writes, log)


if __name__ == "__main__":
    main()
