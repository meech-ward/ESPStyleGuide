"""Isolated US LILYGO VER1 bench. Never print raw module output or link credentials."""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
from pathlib import Path
import re
import secrets
import time


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def record(*args):
    print(*args, flush=True)


def attach(tag, stack):
    import serial
    from serial.tools.list_ports import comports

    require(re.fullmatch("[0-9a-f]{16}", tag), "Bad USB selector")
    lock = stack.enter_context((Path.home() / "esp-bench" / (tag + ".lock")).open("a"))
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    node, = [p.device for p in comports() if (p.vid, p.pid) == (0x303a, 0x1001) and p.serial_number
             and hashlib.sha256(p.serial_number.lower().encode()).hexdigest()[:16] == tag]
    return stack.enter_context(serial.Serial(node, 115200, timeout=.025, write_timeout=1, exclusive=True))


def wait_ready(ports, expected):
    # One HELLO per board. Poll both ports under a shared deadline, even
    # when a previous exchange left one port with a long read timeout.
    pending = dict.fromkeys(ports, b"")
    with ExitStack() as restore:
        for p in ports.values():
            restore.callback(setattr, p, "timeout", p.timeout)
            p.timeout = 0
        deadline = time.monotonic() + 2
        while pending:
            for role, partial in tuple(pending.items()):
                require(time.monotonic() < deadline, f"{role}: missing or incomplete UART READY prompt")
                lines = (partial + ports[role].read(2048)).split(b"\n")
                pending[role] = lines.pop()
                require(len(pending[role]) <= 2048, f"{role}: overlong USB line")
                for line in lines:
                    if line.startswith(b"UART READY"):
                        require(line.removesuffix(b"\r") == expected,
                                f"{role}: UART READY firmware or serial profile mismatch")
                        require(role in pending, f"{role}: duplicate UART READY prompt")
                        del pending[role]
            if pending:
                time.sleep(.01)


def reset(ports, elf):
    for p in ports.values():
        p.dtr = False
        p.rts = True
    time.sleep(.18)
    for p in ports.values():
        p.rts = False
    time.sleep(.65)
    for p in ports.values():
        p.reset_input_buffer()
        p.write(b"\nHELLO\n")
    expected = f"UART READY rx=4 tx=5 baud=115200 elf={elf}"
    wait_ready(ports, expected.encode("ascii"))
    for role in ports:
        record(role, expected)


def relay(ports):
    for p in ports.values():
        p.write(b"RELAY\n")
    time.sleep(.15)
    for p in ports.values():
        require(b"UART RELAY" in p.read(4096).splitlines(), "Relay start failed")


def command(p, cmd, delay=.13):
    p.reset_input_buffer()
    p.write(b"AT+" + cmd.encode("ascii") + b"\n")
    time.sleep(delay)
    return p.read(8192)


def query(p, cmd, pattern):
    # An unsolicited line can split a response. Repeat read-only queries only.
    for _ in range(3):
        raw = command(p, cmd)
        matches = re.findall(rb"(?:^|\n|\x1b\[0m)" + pattern + rb"\r\n", raw)
        if len(matches) == 1:
            return matches[0].decode("ascii")
    raise RuntimeError(f"No unambiguous answer for {cmd}")


def profile(ports):
    addresses = {}
    for role, p in ports.items():
        expected = {"VERSION": "v1.6.4.3-28977, app:0", "BSS_BW": "2MHz",
                    "CHAN_LIST": "9080,9160,9240", "KEYMGMT": "WPA-PSK", "TXPOWER": "6dbm"}
        for field, wanted in expected.items():
            cmd = "VERSION=?" if field == "VERSION" else field + "?"
            value = query(p, cmd, rb"\+" + field.encode() + rb":([^\r\n]+)")
            require(value == wanted, f"Unexpected {field}")
        mac = query(p, "MAC_ADDR=?", rb"mac addr=((?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2})")
        addresses[role] = mac.replace("-", "")
        mcs = query(p, "TX_MCS?", rb"\+TX_MCS:(255|[0-7])")
        record(role, "profile version=1.6.4.3-28977 bw=2MHz channels=9080,9160,9240 key=WPA-PSK power=6",
               "mcs=" + mcs)
    require(len(set(addresses.values())) == 2, "Expected distinct modules")
    return addresses


def set_value(p, key, value):
    reply = command(p, f"{key}={value}", .45)
    require(b"OK\r\n" in reply and b"ERROR" not in reply, f"Missing acknowledgement for {key}")


def confirm(ports, connected=True):
    until = time.monotonic() + 12
    while time.monotonic() < until:
        if all(query(p, "CONN_STATE", rb"\+(CONNECTED|DISCONNECT)") ==
               ("CONNECTED" if connected else "DISCONNECT") for p in ports.values()):
            break
    else:
        raise RuntimeError("Association deadline expired")
    frequencies = []
    for role, p in ports.items():
        mode = query(p, "MODE?", rb"\+MODE:(ap|sta)")
        require(mode == (role if connected else "sta"), "Wrong radio role")
        if connected:
            frequencies.append(query(p, "CUR_FREQ?", rb"\+CUR_FREQ:(9080|9160|9240)"))
    if connected:
        require(len(set(frequencies)) == 1, "Radios on different channels")
        record("pair connected freq=" + frequencies[0])
    else:
        record("pair disconnected")


def interrupt(ports):
    # This changes one radio's role and writes its settings. No S3 reset
    # could exercise association loss because the radio has its own reset.
    try:
        set_value(ports["ap"], "MODE", "STA")
        confirm(ports, False)
        time.sleep(2)
        confirm(ports, False)
    finally:
        set_value(ports["ap"], "MODE", "AP")
    confirm(ports)


def exercise(ports, addresses, initiator, faults):
    run = secrets.randbelow(0xffffffff) + 1
    responder = "sta" if initiator == "ap" else "ap"
    actions = {responder: "DROP" if faults else "ECHO", initiator: "PING"}
    record(f"pair run={run:08x} ping={initiator} faults={int(faults)}")
    for role, action in actions.items():
        peer = initiator if role == responder else responder
        p = ports[role]
        p.timeout = .5
        p.write(f"{action} {run:08x} {addresses[role]} {addresses[peer]}\n".encode())
        line = p.read_until(size=160)
        expected = f"WIRE start role={action} run={run:08x}"
        require(line.rstrip() == expected.encode(), "Missing start on " + role)
        record(role, expected)

    end = time.monotonic() + 20
    done = set()
    while len(done) < 2 and time.monotonic() < end:
        for role, p in ports.items():
            if role in done or not p.in_waiting:
                continue
            line = p.read_until(size=160)
            require(re.fullmatch(rb"WIRE [a-z]+(?: [a-z_]+=[0-9]+)+\r?\n", line),
                    "Unknown or truncated ESP response")
            record(role, line.decode().strip())
            if line.startswith(b"WIRE end "):
                require(b"error=0 " in line, "ESP exchange failed")
                done.add(role)
        time.sleep(.002)
    require(len(done) == 2, "Exercise deadline expired")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap")
    parser.add_argument("sta")
    parser.add_argument("elf")
    parser.add_argument("--ping", choices=("ap", "sta"), default="sta")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--interrupt", action="store_true", help="Temporarily set AP to STA, writes radio flash")
    args = parser.parse_args()
    require(args.ap != args.sta and re.fullmatch("[0-9a-f]{64}", args.elf), "Check selectors and image")
    with ExitStack() as stack:
        ports = {role: attach(getattr(args, role), stack) for role in ("ap", "sta")}
        reset(ports, args.elf)
        try:
            relay(ports)
            addresses = profile(ports)
            confirm(ports)
            if args.interrupt:
                interrupt(ports)
                require(profile(ports) == addresses, "Radio identity changed")
            reset(ports, args.elf)
            exercise(ports, addresses, args.ping, args.faults)
        finally:
            reset(ports, args.elf)
        record("pair idle")


if __name__ == "__main__":
    main()
