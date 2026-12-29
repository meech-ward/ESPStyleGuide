"""Relay a line-oriented local peer to one or two verified boards on the Linux USB host."""
import argparse
from contextlib import ExitStack
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time


class TrialError(Exception):
    """A public, fixed explanation that never includes command arguments."""


def check(condition, reason):
    if not condition:
        raise TrialError(reason)


def public(line):
    # Provisioning belongs to bench.py join. Never log its input or echoed values.
    if re.search(r"(?i)\b(?:join|ssid|password|passphrase|psk|secret|authorization|bearer|"
                 r"token|api_key)\b|wifi:connected with|\t", line):
        return "<private>"
    if re.match(r"(?i)^(?:ssh:|Connection to \S+ (?:closed|reset)|\S+@\S+:)", line):
        return "<peer transport diagnostic>"
    line = re.sub(r"(?i)\b(TAHI|TALO):0x[0-9a-f]+", r"\1:<id>", line)
    line = re.sub(r"/tmp/esp-[^/\s]+/", "<bench>/", line)
    line = re.sub(r"(?i)\b(?:[a-f0-9]{2}[:-]){5,7}[a-f0-9]{2}\b", "<MAC>", line)
    line = re.sub(r"(?<!\d)(?:\d+\.){3}\d+(?!\d)", "<IPv4>", line)
    return re.sub(r"(?i)(?<!\w)(?:[a-f0-9]{0,4}:){2,7}[a-f0-9]{0,4}(?!\w)", "<IPv6>", line)


def lines(streams, deadline):
    # Do not block one board while another delivers a partial line.
    with selectors.DefaultSelector() as selector:
        for role, stream in streams.items():
            selector.register(stream, selectors.EVENT_READ, role)
        buffers = {role: b"" for role in streams}
        while selector.get_map():
            remaining = deadline - time.monotonic()
            check(remaining > 0, "deadline expired")
            for key, _ in selector.select(remaining):
                role = key.data
                block = os.read(key.fd, 8192)
                if not block:
                    check(not buffers[role], "truncated line")
                    selector.unregister(key.fileobj)
                    yield role, None
                    continue
                parts = (buffers[role] + block).split(b"\n")
                check(all(len(part) <= 16384 for part in parts), "oversize line")
                buffers[role] = parts.pop()
                for part in parts:
                    yield role, part.rstrip(b"\r").decode("utf-8", "replace")


def command(request, source):
    c6 = {"SOURCE": "SOURCE " + source, "PAUSE": "SOURCE 0.0.0.0", "DROP": "DROP"}
    if request.startswith("USB C6 ") and request[7:] in c6:
        return "C6", c6[request[7:]]
    check(request.startswith("USB S3 "), "unknown USB request")
    line = request[7:]
    if line in ("WAIT", "LEAVE", "GONE") or re.fullmatch(r"(?:LINK|CUT|HOLD) [0-9a-f]{8}", line):
        return "S3", line
    read = re.fullmatch(r"READ (-?[0-9]{1,3})", line)
    if read and -100 <= int(read[1]) <= 100:
        return "S3", line
    write = re.fullmatch(r"WRITE ([0-9]{1,10}) (-?[0-9]{1,3}) ([0-9]{1,3})", line)
    if write and int(write[1]) <= 0xffffffff and -100 <= int(write[2]) <= 155 and int(write[3]) <= 255:
        return "S3", line
    raise TrialError("invalid S3 request")


def healthy(role, line):
    if re.search(r"(?i)abort\(|panic|assert failed|ESP_ERROR_CHECK failed|brownout|task_wdt|"
                 r"watchdog|Guru Meditation|reboot|^rst:|^ESP-ROM|^WIFI READY|^LIGHT ready|"
                 r"^WS ready|^RESET\b|^FAIL\b|^END FAIL|^COMMAND|^WIFI invalid|^LIGHT advertise status=[1-9]", line):
        return False
    # Deliberate Wi-Fi loss and a closed Pi listener cause SDK transport errors.
    if re.match(r"^E \(", line):
        return role == "C6" and bool(re.match(
            r"E \(\d+\) (?:esp-tls|transport_base|transport_ws|httpd_[a-z_]+): ", line))
    return True


class Relay:
    def __init__(self, source, send, emit):
        self.source, self.send, self.emit = source, send, emit
        self.pending = None
        self.hold = None
        self.paused = False

    def request(self, request):
        check(self.pending is None, "overlapping USB requests")
        role, line = command(request, self.source)
        if role == "C6":
            self.send(role, line)
            self.pending = line
            return
        if line == "WAIT":
            check(self.hold, "WAIT without HOLD")
            if self.hold == "done":
                self.hold = None
                self.emit("OK")
            else:
                self.pending = "WAIT"
            return
        check(not self.hold, "collect HOLD before issuing another S3 request")
        self.send(role, line)
        if line.startswith("HOLD "):
            self.hold = "running"
            self.emit("OK")  # Dispatched. Only WAIT can acknowledge completion.
        else:
            self.pending = "S3"

    def notice(self, role, line):
        if not line:
            return
        self.emit(role + " " + public(line))
        check(healthy(role, line), "fatal board diagnostic")
        if role == "S3" and line.startswith("END"):
            check(line == "END PASS", "unexpected S3 result")
            if self.hold == "running":
                if self.pending != "WAIT":
                    self.hold = "done"
                    return
                self.hold = None
            else:
                check(self.pending == "S3", "unexpected S3 completion")
        elif role == "C6" and line.startswith("WIFI source="):
            check(line == "WIFI source=ok" and (self.pending or "").startswith("SOURCE "),
                  "unexpected C6 source result")
            self.paused = self.pending == "SOURCE 0.0.0.0"
        elif role == "C6" and line.startswith("WIFI drop="):
            check(line == "WIFI drop=ESP_OK" and self.pending == "DROP", "unexpected C6 drop result")
        else:
            return
        self.pending = None
        self.emit("OK")


def devices_loop(ports, source, timeout, stream, emit):
    def send(role, line):
        data = ("\n" + line + "\n").encode("ascii")
        check(ports[role].write(data) == len(data), "short USB write")

    relay = Relay(source, send, emit)
    closing = False
    try:
        emit("READY")
        for role, line in lines({**ports, "IN": stream}, time.monotonic() + timeout):
            if role == "IN":
                if line is None:
                    check(not relay.hold and not relay.pending, "uncollected USB result")
                    if relay.paused:
                        break
                    closing = True
                    relay.request("USB C6 PAUSE")
                else:
                    check("S3" in ports or line.startswith("USB C6 "), "C6-only trial")
                    relay.request(line)
            else:
                check(line is not None, "USB stream closed")
                relay.notice(role, line)
                if closing and relay.paused:
                    break
        check(relay.paused, "no C6 pause acknowledgement")
    finally:
        if not relay.paused or relay.pending:
            # The peer may fail while the S3 is still busy. Clear the C6 before
            # giving up the lock, even if the parent already closed its pipe.
            send("C6", "SOURCE 0.0.0.0")
            for _, row in lines({"C6": ports["C6"]}, time.monotonic() + 1):
                check(row is not None, "C6 closed during cleanup")
                if row:
                    emit("C6 " + public(row))
                if row == "WIFI source=ok":
                    break
    emit("CLOSED")


def selectors_for(c6, sense):
    tags = {"C6": c6}
    if sense is not None:
        tags["S3"] = sense
    check(len(set(tags.values())) == len(tags) and
          all(re.fullmatch("[0-9a-f]{16}", t) for t in tags.values()), "invalid USB selectors")
    return tags


def deck():
    import fcntl
    import serial

    spec = json.loads(sys.stdin.buffer.readline())
    tags = selectors_for(spec["c6"], spec["sense"])
    with ExitStack() as stack:
        for tag in sorted(tags.values()):
            lock = stack.enter_context((Path.home() / "esp-bench" / (tag + ".lock")).open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # locate() is supplied by the standard bench fragment sent on stdin.
        ports = {role: stack.enter_context(serial.Serial(str(locate(tag)), 115200, timeout=0,
                                                        write_timeout=1, exclusive=True))
                 for role, tag in tags.items()}
        time.sleep(.25)
        for port in ports.values():
            port.reset_input_buffer()
        source = str(ipaddress.IPv4Address(spec["source"]))
        devices_loop(ports, source, spec["timeout"], sys.stdin.buffer, lambda row: print(row, flush=True))


def start(argv, *, stderr=subprocess.DEVNULL):
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0)


def write(stream, data):
    while data:
        sent = stream.write(data)
        check(sent, "short pipe write")
        data = data[sent:]


def finish(child):
    if child is None:
        return
    child.stdin.close()
    if child.poll() is None:
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    child.stdout.close()
    if child.stderr:
        child.stderr.close()


def experiment(usb, peer_args, timeout):
    began = time.monotonic()
    deadline = began + timeout

    def log(role, line):
        print(int((time.monotonic() - began) * 1000), role, public(line), flush=True)

    peer = None
    closed = waiting = False
    try:
        # Start the peer only once all requested locks and serial ports are held.
        with selectors.DefaultSelector() as selector:
            selector.register(usb.stdout, selectors.EVENT_READ)
            check(selector.select(max(0, deadline - time.monotonic())) and
                  usb.stdout.readline(64) == b"READY\n", "could not acquire requested USB boards")
        log("RELAY", "READY")
        peer = start(peer_args, stderr=subprocess.PIPE)
        for role, line in lines({"USB": usb.stdout, "PI": peer.stdout, "PIERR": peer.stderr}, deadline):
            if role == "PIERR":
                if line is not None:
                    log(role, line)
            elif role == "PI":
                if line is None:
                    check(not waiting, "Pi exited before OK")
                    usb.stdin.close()  # Ask the Deck to pause the C6 before releasing its locks.
                else:
                    log(role, line)
                    if line.lstrip().upper().startswith("USB"):
                        check(not waiting, "overlapping peer requests")
                        command(line, "0.0.0.0")
                        write(usb.stdin, (line + "\n").encode("ascii"))
                        waiting = True
            elif line is None:
                check(closed, "Deck exited unexpectedly")
            elif line == "OK":
                if waiting:
                    log("RELAY", "OK")
                    write(peer.stdin, b"OK\n")
                    waiting = False
                else:
                    check(usb.stdin.closed, "unrequested OK")
            elif line == "CLOSED":
                check(usb.stdin.closed and not closed, "unexpected Deck shutdown")
                closed = True
                log("RELAY", line)
            elif line.startswith(("S3 ", "C6 ")):
                log(*line.split(" ", 1))
            else:
                if line.startswith("FAILED "):
                    log("RELAY", line)
                raise TrialError("Deck rejected trial")
        check(closed and peer.wait(timeout=max(0, deadline - time.monotonic())) == 0 and
              usb.wait(timeout=max(0, deadline - time.monotonic())) == 0, "trial subprocess failed")
    finally:
        usb.stdin.close()
        finish(peer)


def main_relay():
    parser = argparse.ArgumentParser(description=__doc__)
    boards = parser.add_mutually_exclusive_group(required=True)
    boards.add_argument("--sense")
    boards.add_argument("--c6-only", action="store_true", help="reserve just the C6 USB port")
    for arg in ("host", "c6", "source"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("peer", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    check(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", args.host), "invalid host")
    selectors_for(args.c6, args.sense)
    check(0 < args.timeout <= 3600 and len(args.peer) > 1 and args.peer[0] == "--",
          "use --timeout 1..3600 and -- followed by a local peer command")
    source = ipaddress.IPv4Address(args.source)
    check(not source.is_unspecified, "select a source address")
    here = Path(__file__).resolve()
    bench = next(base / "Examples/Bench/bench.py" for base in here.parents
                 if (base / "Examples/Bench/bench.py").is_file())
    code = bench.read_bytes() + b"\n" + here.read_bytes()
    spec = dict(c6=args.c6, sense=args.sense, source=str(source), timeout=args.timeout)
    remote = ("~/esp-bench/.venv/bin/python -u -c 'import sys; "
              f"exec(sys.stdin.buffer.read({len(code)}), {{\"__name__\":\"light_relay\"}})'")
    usb = start(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=6", args.host, remote])
    try:
        write(usb.stdin, code + json.dumps(spec).encode() + b"\n")
        experiment(usb, args.peer[1:], args.timeout)
    finally:
        finish(usb)


if __name__ == "light_relay":
    try:
        deck()
    except TrialError as error:
        print("FAILED", error, flush=True)
        raise SystemExit(1)
    except (Exception, SystemExit):
        print("FAILED USB setup or I/O", flush=True)
        raise SystemExit(1)
elif __name__ == "__main__":
    try:
        main_relay()
    except TrialError as error:
        raise SystemExit(str(error))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise SystemExit("relay I/O, address or timeout error")
