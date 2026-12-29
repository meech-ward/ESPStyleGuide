"""Observe a freshly joined reuse panel against a live Room Monitor."""
import argparse
from ipaddress import IPv4Address
from pathlib import Path
import re
import sys
import time

sys.path.append(str(Path(__file__).resolve().parents[2] / "OfflineStorage/Endurance"))
from run import bench, serial_port


def capture(port, log, address, cycles):
    bench.require(1 <= cycles <= 100, "Choose 1 to 100 complete cycles")
    bench.require(address.is_private and not (address.is_loopback or address.is_unspecified or
                  address.is_reserved or address.is_link_local), "Use a private test network")
    port.reset_input_buffer()
    port.write(f"\nSOURCE {address}\n".encode())
    lines = bench.serial_lines(port, time.monotonic() + 15)
    bench.require(any(line == "WIFI source=ok" for line in lines), "Panel did not accept source")
    n = 0
    for line in bench.serial_lines(port, time.monotonic() + 300 * cycles):
        bench.require(not line.startswith(("DISPLAY halted", "ESP-ROM:", "rst:", "Guru Meditation Error")),
                      "Interrupted display trial")
        if line.startswith("FETCH "):
            row = re.match(r"FETCH n=(\d+) ", line)
            bench.require(row and int(row[1]) == n + 1, "Missing poll or previous source still selected")
            n += 1
        elif not line.startswith("DISPLAY state=") or n == 0:
            continue
        print(line, file=log, flush=True)
        if n == 48 * cycles and line.startswith("DISPLAY state=") and f" poll={n} " in line:
            return
    raise SystemExit("Timed out before last display update")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", required=True, help="panel board USB digest")
    parser.add_argument("--source", type=IPv4Address, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--cycles", type=int, required=True)
    args = parser.parse_args()
    with serial_port(args.id) as port, args.log.open("x", encoding="ascii") as stream:
        time.sleep(.2)
        capture(port, stream, args.source, args.cycles)
