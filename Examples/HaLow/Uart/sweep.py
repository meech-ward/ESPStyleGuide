"""Send a fresh binary challenge in each direction over UART relay mode."""
import argparse
from contextlib import ExitStack
import re
import secrets
import time

from trial import attach, confirm, profile, record, relay, require, reset


def read_until(port, expected, timeout):
    until = time.monotonic() + timeout
    raw = bytearray()
    while time.monotonic() < until and len(raw) < 8192:
        raw.extend(port.read(max(1, port.in_waiting)))
        if expected in raw and time.monotonic() < until:
            return True
    return False


def send(ports, addresses, source, size, cycle):
    destination = "sta" if source == "ap" else "ap"
    tx, rx = ports[source], ports[destination]
    endpoints = bytes.fromhex(addresses[destination] + addresses[source])
    body = secrets.token_bytes(size - 14)
    frame = endpoints + b"00" + body
    expected = f"+RXDATA:{size}\r\n".encode() + endpoints + b"HI" + body
    tx.reset_input_buffer()
    rx.reset_input_buffer()
    tx.write(f"AT+TXDATA={size}\n".encode())
    require(read_until(tx, b"OK\r\n", .5), "Missing TX prompt")
    require(tx.write(frame) == size, "Truncated UART write")
    if not read_until(tx, b"OK\r\n", 1):
        record(f"{source} cycle={cycle} bytes={size} accepted=unknown")
        raise RuntimeError("Missing TX acceptance")
    matched = read_until(rx, expected, .5)
    record(f"{source} cycle={cycle} bytes={size} accepted=1 matched={int(matched)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap")
    parser.add_argument("sta")
    parser.add_argument("elf")
    args = parser.parse_args()
    require(args.ap != args.sta and re.fullmatch("[0-9a-f]{64}", args.elf), "Check selectors and firmware")
    with ExitStack() as stack:
        ports = {role: attach(getattr(args, role), stack) for role in ("ap", "sta")}
        reset(ports, args.elf)
        try:
            relay(ports)
            addresses = profile(ports)
            confirm(ports)
            for cycle in range(1, 11):
                for size in (24, 64, 128, 256, 480, 512):
                    for role in ("ap", "sta"):
                        send(ports, addresses, role, size, cycle)
            confirm(ports)
        finally:
            reset(ports, args.elf)
        record("pair idle")


if __name__ == "__main__":
    main()
