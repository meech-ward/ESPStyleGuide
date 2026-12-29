"""Capture the already joined AIR_TRACE panel for the duration of a monitor run."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import time

from run import bench, serial_port


def capture(port, log, address):
    port.reset_input_buffer()
    port.write(f"\nSOURCE {address}\n".encode())
    started = time.monotonic()
    lines = bench.serial_lines(port, started + 15)
    bench.require(any(line == "WIFI source=ok" for line in lines), "Panel did not accept SOURCE")
    for line in bench.serial_lines(port, started + 12 * 3600 + 1200):
        bench.require(not line.startswith(("rst:0x", "ESP-ROM:", "DISPLAY halted")), "Panel stopped or restarted")
        if line.startswith(("DISPLAY state=", "POLL n=")):
            print(line, file=log, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True)
    parser.add_argument("--source", type=IPv4Address, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    addr = args.source
    bench.require(addr.is_private and not (addr.is_loopback or addr.is_unspecified or addr.is_reserved
                  or addr.is_link_local), "Use the monitor address on the isolated network")
    with serial_port(args.id) as port, args.log.open("x") as output:
        time.sleep(.2)
        capture(port, output, addr)
