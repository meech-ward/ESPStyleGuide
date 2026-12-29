"""Observe a request, withdraw its AP before answering, then restore the pair."""
import argparse
from contextlib import ExitStack
import re
import secrets
import time

from sweep import read_until
from trial import attach, confirm, profile, query, record, relay, require, reset, set_value


def run_cut(ports, addresses, elf):
    station = {"sta": ports["sta"]}
    ap, sta = ports["ap"], ports["sta"]
    reset(station, elf)
    run = secrets.randbelow(0xffffffff) + 1
    # Independently construct the exact first request as the AP receives it.
    header = bytes.fromhex(addresses["ap"] + addresses["sta"]) + b"HI"
    wanted = b"+RXDATA:24\r\n" + header + b"Q1" + run.to_bytes(4, "big") + b"\x01\0\r\n"
    ap.reset_input_buffer()
    sta.timeout = .5
    start = time.monotonic_ns()

    def elapsed():
        return (time.monotonic_ns() - start) // 1000

    def event(pattern):
        raw = sta.read_until(size=160)
        require(re.fullmatch(b"WIRE " + pattern + rb"\r?\n", raw), "Unexpected station response")
        line = raw.decode().strip()
        record("sta", line)
        return line

    record(f"cut run={run:08x}")
    sta.write(f"PING {run:08x} {addresses['sta']} {addresses['ap']}\n".encode())
    event(f"start role=PING run={run:08x}".encode())
    event(b"accepted seq=1 try=1 bytes=24")
    require(read_until(ap, wanted, .5), "Did not see the full first request")
    record("cut received seq=1 bytes=24 us=" + str(elapsed()))
    try:
        # The AP S3 stays in relay mode. No application reply is sent.
        set_value(ap, "MODE", "STA")
        require(query(ap, "MODE?", rb"\+MODE:(ap|sta)") == "sta", "AP did not change roles")
        require(query(ap, "CONN_STATE", rb"\+(CONNECTED|DISCONNECT)") == "DISCONNECT",
                "AP still connected")
        offline = elapsed()
        record("cut ap_offline us=" + str(offline))
        require(offline < 1_000_000, "Unconfirmed cut before the first deadline")
        sta.timeout = 2.5
        for _ in range(3):
            line = event(rb"[a-z]+(?: [a-z_]+=[0-9]+)+")
            if line.startswith("WIRE end "):
                require("error=0 " not in line, "Unexpected success without reply")
                break
        else:
            raise RuntimeError("Station failed to stop")
        record("cut stopped us=" + str(elapsed()))
        sta.timeout = .025
        reset(station, elf)
        relay(station)
        confirm(ports, False)
    finally:
        sta.timeout = .025
        set_value(ap, "MODE", "AP")
    confirm(ports)
    require(profile(ports) == addresses, "Radio identity changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap")
    parser.add_argument("sta")
    parser.add_argument("elf")
    parser.add_argument("--interrupt", required=True, action="store_true", help="Writes AP role twice")
    args = parser.parse_args()
    require(args.ap != args.sta and re.fullmatch("[0-9a-f]{64}", args.elf), "Check selectors and image")
    with ExitStack() as stack:
        ports = {role: attach(getattr(args, role), stack) for role in ("ap", "sta")}
        reset(ports, args.elf)
        try:
            relay(ports)
            addresses = profile(ports)
            confirm(ports)
            run_cut(ports, addresses, args.elf)
        finally:
            reset(ports, args.elf)
        record("pair idle")


if __name__ == "__main__":
    main()
