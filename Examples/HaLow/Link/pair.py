"""Run a bounded HaLow exercise on the USB host. Never persist the generated credentials."""
import argparse
import fcntl
import hashlib
from pathlib import Path
import re
import secrets
import select
import time


def now():
    return time.monotonic_ns() // 1000


def record(source, event):
    print(now() - origin, source, event, flush=True)


class Board:
    def __init__(self, role, tag, elf):
        if not re.fullmatch("[0-9a-f]{16}", tag) or not re.fullmatch("[0-9a-f]{64}", elf):
            raise ValueError("Bad device or firmware digest")
        self.role, self.tag, self.elf = role, tag, elf
        self.lock = (Path.home() / "esp-bench" / (tag + ".lock")).open("a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.port = self.open()
        self.pending = b""
        self.state = "new"
        self.last_ready = 0

    def open(self):
        import serial
        from serial.tools.list_ports import comports

        node, = [p.device for p in comports()
                 if (p.vid, p.pid) == (0x303a, 0x1001) and p.serial_number
                 and hashlib.sha256(p.serial_number.lower().encode()).hexdigest()[:16] == self.tag]
        return serial.Serial(node, 115200, timeout=0, write_timeout=1, exclusive=True)

    def reset(self):
        record(self.role, "RESET")
        self.port.reset_input_buffer()
        self.port.dtr = False
        self.port.rts = True
        time.sleep(.18)
        self.port.rts = False
        self.pending = b""
        self.state = "reset"

    def read(self):
        import serial

        try:
            data = self.port.read(4096)
        except (OSError, serial.SerialException):
            self.port.close()
            for _ in range(30):
                try:
                    time.sleep(.08)
                    self.port = self.open()
                    break
                except (ValueError, OSError, serial.SerialException):
                    continue
            else:
                raise RuntimeError("USB reopen failed")
            return
        self.pending += data
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            row = line.rstrip(b"\r").decode("ascii", "replace")
            if "USB_UART_CHIP_RESET" in row:
                if self.state != "reset":
                    raise RuntimeError("Unexpected reset")
                self.state = "rom"
            if self.state == "reset":
                continue
            if row.startswith(("assert ", "abort()", "Guru Meditation", "Brownout", "panic")):
                record(self.role, row[:200])
                self.state = "panic"
            if row.startswith(("Backtrace:", "PC      :", "EXCVADDR")):
                record(self.role, row[:512])
                if row.startswith("Backtrace:"):
                    raise RuntimeError("Firmware failure")
            if self.state == "panic" and "ESP-ROM" in row:
                raise RuntimeError("Firmware reset")
            if row.startswith("LINK boot "):
                if self.state != "rom" or row != f"LINK boot role={self.role} elf={self.elf}":
                    raise RuntimeError("Unexpected firmware")
                self.state = "boot"
            if row.startswith("LINK initialized "):
                if self.state != "boot" or row != (
                        "LINK initialized country=US channels=25,27,26 max_dbm=5 provisioned=0"):
                    raise RuntimeError("Wrong radio profile")
                self.state = "initialized"
            if row.startswith("WIFI READY "):
                if self.state not in ("initialized", "ready") or row != f"WIFI READY role={self.role} elf={self.elf}":
                    raise RuntimeError("Unexpected ready line")
                self.last_ready = now()
                if self.state == "ready":
                    continue
                self.state = "ready"
            if row.startswith(("LINK ", "WIFI ", "UDP ", "TCP ", "MEDIA ")):
                record(self.role, row)
                if row.startswith(("LINK stopped ", "LINK serve_error=")):
                    raise RuntimeError("Firmware stopped")
                yield row
        if len(self.pending) > 8192:
            raise RuntimeError("Oversized USB response")

    def join(self, name, password, kind="join"):
        if self.state != "ready":
            raise RuntimeError("Firmware has not been verified")
        self.state = "active"
        record(self.role, "TEST " + kind)
        self.port.write(b"\nJOIN " + name + b"\t" + password + b"\n")


def events(boards):
    available, _, _ = select.select([b.port for b in boards], [], [], .05)
    for board in boards:
        if board.port in available:
            for row in board.read():
                yield board, row


def wait_ready(boards):
    end = now() + 12_000_000
    while now() < end:
        for _ in events(boards):
            pass
        if all(b.state == "ready" for b in boards):
            return
    raise RuntimeError("USB boot timeout")


def exercise(ap, station, case, rounds):
    boards = [ap, station]
    name = b"bench-" + secrets.token_hex(6).encode()
    password = secrets.token_hex(16).encode()
    for board in boards:
        board.reset()
    wait_ready(boards)
    if case == "idle":
        return
    try:
        ap.join(name, password)
        deadline = now() + (35 if case == "short" else 135) * 1_000_000
        count = 0
        burst = None
        transfers = {ap: 0, station: 0}
        tcp = case in ("tcp", "tcp-restart")
        interrupt_at = None
        outage = None
        wrong = False
        while now() < deadline:
            for board, row in events(boards):
                if board is ap and row == "WIFI ip=192.0.2.1" and station.state == "ready":
                    if case == "wrong" and not wrong:
                        station.join(name, secrets.token_hex(16).encode(), "wrong")
                        wrong = True
                        outage = now()
                    else:
                        station.join(name, password)
                if board is station and wrong and outage and row.startswith(("LINK up=1", "WIFI ip=", "UDP ")):
                    raise RuntimeError("Unexpected association")
                if (tcp and row.startswith("UDP ")) or (not tcp and row.startswith("TCP ")):
                    raise RuntimeError("Unexpected firmware transport")
                if board is station and row.startswith("UDP START "):
                    if burst is not None:
                        raise RuntimeError("Missing UDP summary or stack sample")
                    burst = 0
                if board is station and row.startswith("UDP REPLY "):
                    if not isinstance(burst, int) or f" seq={burst + 1} " not in row:
                        raise RuntimeError("Incomplete UDP reply sequence")
                    burst += 1
                if board is station and row.startswith("UDP END "):
                    if burst != 20:
                        raise RuntimeError("Incomplete UDP burst")
                    burst = "done"
                if board is station and row.startswith("LINK matched="):
                    if burst != "done":
                        raise RuntimeError("Missing UDP burst summary")
                    burst = None
                    count += 1
                    if count >= rounds and not outage:
                        record("test", "complete")
                        return
                if board is station and case == "restart" and count == 1 and outage is None and (
                        row.startswith("UDP REPLY ") and " seq=5 state=ok " in row):
                    ap.reset()
                    outage = now()
                if tcp and row.startswith("LINK tcp="):
                    if not row.startswith("LINK tcp=0 "):
                        if case == "tcp-restart" and board is station and transfers[station] == 1:
                            continue
                        raise RuntimeError("TCP transfer failed")
                    transfers[board] += 1
                    if case == "tcp-restart" and min(transfers.values()) == 1 and sum(transfers.values()) == 2:
                        # The station sleeps two seconds before the next 256 KiB transfer.
                        interrupt_at = now() + 3_000_000
                    if min(transfers.values()) >= rounds:
                        record("test", "complete")
                        return
            if interrupt_at and now() >= interrupt_at:
                ap.reset()
                outage = now()
                interrupt_at = None
            if outage and now() - outage > 8_000_000:
                if case in ("restart", "tcp-restart") and ap.state == "ready":
                    ap.join(name, password, "rejoin")
                    outage = None
                elif case == "wrong":
                    station.reset()
                    wait_ready([station])
                    station.join(name, password, "retry")
                    outage = None
        raise RuntimeError("Exercise deadline expired")
    finally:
        for board in reversed(boards):
            try:
                board.reset()
            except Exception:
                record(board.role, "RESET FAILED")
        wait_ready(boards)
        record("test", "idle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["idle", "short", "steady", "restart", "wrong", "tcp", "tcp-restart"])
    parser.add_argument("rounds", type=int, choices=range(1, 26))
    parser.add_argument("ap_tag")
    parser.add_argument("ap_elf")
    parser.add_argument("station_tag")
    parser.add_argument("station_elf")
    args = parser.parse_args()
    if args.case in ("restart", "tcp-restart") and args.rounds < 3:
        parser.error("Restart exercises need at least three rounds")
    origin = now()
    exercise(Board("ap", args.ap_tag, args.ap_elf),
             Board("station", args.station_tag, args.station_elf), args.case, args.rounds)
    record("test", "done")
